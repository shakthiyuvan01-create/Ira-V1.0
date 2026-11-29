"""core/tasks/brain.py — one round of a tool-calling model.

The engine drives the loop; this answers one question: given the conversation
so far and the tools on offer, what does the model say or call next?

It walks the same Gemini ladder and cooldowns as core/gemini.py, with one
difference. gemini.call() leads with a Live rung and can fall to a provider
through a path that passes no tools — right for one-shot calls, wrong here,
where a turn landing on either would come back as prose describing a call.
So this uses the ladder's REST models, and makes the configured provider a
real tool-calling rung.

Turns are stored vendor-neutral, so a task that began on Gemini can continue on
a fallback provider, and survives a restart:

    {"role": "user",  "text"}
    {"role": "model", "text", "calls": [{id, name, args, sig}]}
    {"role": "tool",  "results": [{id, name, result}]}

Gemini 3 attaches a thought signature to every function call and rejects the
next request without it, so signatures are kept with the history; a model that
rejects another model's signatures after a fallback is asked again without them.
"""
from __future__ import annotations

import base64
import json
import time


class NoModel(RuntimeError):
    """Nothing answered. `transient` means waiting is likely to help: quota,
    an overloaded model, a dropped connection — as opposed to no key at all."""

    def __init__(self, message: str, transient: bool):
        super().__init__(message)
        self.transient = transient


_NETWORK_HINTS = ("connecterror", "connection", "timed out", "timeout", "getaddrinfo",
                  "temporarily", "network", "unreachable", "reset by peer")


def _is_network(msg: str) -> bool:
    low = msg.lower()
    return any(h in low for h in _NETWORK_HINTS)


def to_gemini(turns: list, signatures: bool = True) -> list:
    from google.genai import types

    out = []
    for t in turns:
        if t["role"] == "user":
            out.append(types.Content(role="user", parts=[types.Part(text=t.get("text") or "")]))
        elif t["role"] == "model":
            parts = [types.Part(text=t["text"])] if t.get("text") else []
            for c in t.get("calls") or []:
                kw = {"function_call": types.FunctionCall(name=c["name"], args=c.get("args") or {})}
                if signatures and c.get("sig"):
                    kw["thought_signature"] = base64.b64decode(c["sig"])
                parts.append(types.Part(**kw))
            if parts:
                out.append(types.Content(role="model", parts=parts))
        elif t["role"] == "tool":
            out.append(types.Content(role="user", parts=[
                types.Part.from_function_response(name=r["name"], response={"result": r["result"]})
                for r in t["results"]]))
    return out


def to_openai(turns: list, system: str) -> list:
    msgs = [{"role": "system", "content": system}]
    for t in turns:
        if t["role"] == "user":
            msgs.append({"role": "user", "content": t.get("text") or ""})
        elif t["role"] == "model":
            m = {"role": "assistant", "content": t.get("text") or None}
            if t.get("calls"):
                m["tool_calls"] = [{"id": c["id"], "type": "function", "function": {
                    "name": c["name"], "arguments": json.dumps(c.get("args") or {})}}
                    for c in t["calls"]]
            msgs.append(m)
        elif t["role"] == "tool":
            msgs += [{"role": "tool", "tool_call_id": r["id"], "name": r["name"],
                      "content": str(r["result"])} for r in t["results"]]
    return msgs


def _ask_gemini(model: str, system: str, turns: list, decls) -> dict:
    from google.genai import types

    from core.providers.gemini import GeminiProvider
    if not GeminiProvider().available():
        raise RuntimeError("GEMINI_API_KEY is not configured")
    import os
    from google import genai

    cfg = {"system_instruction": system,
           "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True)}
    if decls:
        cfg["tools"] = [{"function_declarations": decls}]
    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"),
                          http_options=types.HttpOptions(timeout=120_000))
    model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    try:
        resp = client.models.generate_content(model=model, contents=to_gemini(turns),
                                              config=types.GenerateContentConfig(**cfg))
    except Exception as e:
        if "signature" not in str(e).lower():
            raise
        resp = client.models.generate_content(model=model, contents=to_gemini(turns, signatures=False),
                                              config=types.GenerateContentConfig(**cfg))
    cand = (resp.candidates or [None])[0]
    text, calls = [], []
    for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
        if getattr(part, "thought", False):
            continue
        fc = getattr(part, "function_call", None)
        if fc is not None and fc.name:
            sig = getattr(part, "thought_signature", None)
            calls.append({"id": fc.id or f"call_{len(calls)}_{int(time.time() * 1000)}",
                          "name": fc.name, "args": dict(fc.args or {}),
                          "sig": base64.b64encode(sig).decode("ascii") if sig else ""})
        elif getattr(part, "text", None):
            text.append(part.text)
    if not text and not calls:
        raise RuntimeError(f"empty answer ({getattr(cand, 'finish_reason', 'no candidate')})")
    return {"text": "".join(text).strip(), "calls": calls}


def _ask_provider(model: str, system: str, turns: list, decls) -> dict:
    from core.providers.manager import get_provider

    provider = get_provider(model)
    if provider is None or not hasattr(provider, "chat_with_tools"):
        raise RuntimeError(f"{model} cannot run tool calls")
    if not provider.available():
        raise RuntimeError(f"{model} is not configured for background tool calls")

    def lower_schema(value):
        if isinstance(value, list):
            return [lower_schema(item) for item in value]
        if not isinstance(value, dict):
            return value
        return {key: (item.lower() if key == "type" and isinstance(item, str)
                      else lower_schema(item)) for key, item in value.items()}

    tools = [{"type": "function", "function": {
        "name": d["name"], "description": d.get("description", ""),
        "parameters": lower_schema(d.get("parameters", {"type": "OBJECT", "properties": {}})),
    }} for d in (decls or [])]
    response = provider.chat_with_tools(
        to_openai(turns, system), tools, model=None, max_tokens=2200, temperature=0.25
    )
    text = response.get("content") or ""
    calls = []
    for index, call in enumerate(response.get("tool_calls") or []):
        function = call.get("function") or {}
        raw = function.get("arguments") or {}
        if isinstance(raw, str):
            raw = json.loads(raw)
        calls.append({"id": call.get("id") or f"call_{index}",
                      "name": function.get("name", ""), "args": dict(raw), "sig": ""})
    return {"text": text.strip() if isinstance(text, str) else str(text), "calls": calls}


def ask(system: str, turns: list, decls: list | None) -> dict:
    """One model turn: {"text": str, "calls": [...]}. Raises NoModel."""
    import os
    if decls:
        decls = [{key: value for key, value in item.items()
                  if key in ("name", "description", "parameters")}
                 for item in decls]
    from core.providers.manager import provider_order
    rungs = [name for name in provider_order()
             if name in {"gemini", "aimlapi", "xkiro", "openrouter", "ollama", "local_gguf"}]
    if not rungs:
        raise NoModel("no tool-capable provider is configured", transient=False)

    errors, transient = [], False
    for provider in rungs:
        try:
            if provider == "gemini":
                return _ask_gemini(os.getenv("GEMINI_MODEL", "gemini-2.5-flash"), system, turns, decls)
            return _ask_provider(provider, system, turns, decls)
        except Exception as e:
            msg = str(e)
            errors.append(f"{provider}: {msg[:120]}")
            if any(token in msg.lower() for token in ("429", "quota", "rate limit", "503", "504")) or _is_network(msg):
                transient = True
            print(f"[Tasks] {provider} failed: {msg[:160]}")
    raise NoModel("no model answered — " + "; ".join(errors[-3:]), transient=transient)
