"""providers/ollama.py -- Local Ollama provider (chat, text and tool calls).

Talks to Ollama's native /api/chat endpoint so IRA can set the context window,
turn off Qwen3 "thinking" output for snappy voice replies, and run function
tools fully offline.

Configuration (all optional, read from the ignored .env):
    OLLAMA_URL         Server address (default http://127.0.0.1:11434).
    OLLAMA_MODEL       Model tag (default qwen3:4b-instruct).
    OLLAMA_NUM_CTX     Context window in tokens (default 8192).
    OLLAMA_KEEP_ALIVE  How long the model stays loaded (default 30m).
    OLLAMA_TIMEOUT     Seconds to wait for one answer (default 240).
    OLLAMA_MAX_TOOLS   0 sends every tool; otherwise a fixed core set is used (default 8).
    OLLAMA_CORE_TOOLS  Comma-separated core tools (always sent, same order).
    OLLAMA_EXTRA_TOOLS Request-specific tools added after the core (default 3).
    OLLAMA_AUTOSTART   1 to launch "ollama serve" when it is not running (default 1).
    OLLAMA_EXE         Full path to ollama.exe if it is not on PATH.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import requests

from .base import Provider

log = logging.getLogger("providers.ollama")

_BRIEF = ("\nYou are running on the user's own computer. Answer in one or two short "
          "sentences unless the user asks for detail.")
_THINK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)
_WORD_RE = re.compile(r"[a-z][a-z0-9]{2,}")
_STOPWORDS = {
    "the", "and", "for", "you", "your", "with", "this", "that", "use", "can",
    "please", "what", "when", "from", "into", "are", "was", "will", "how",
    "about", "any", "all", "not", "but", "have", "has", "one", "get", "set",
    "ira", "could", "would", "should", "some", "them", "then", "than", "also",
}
# The local model always sees these tools, in this order, so the start of every
# prompt is identical and Ollama can reuse its cache (override: OLLAMA_CORE_TOOLS).
_CORE_TOOLS = (
    "open_app", "web_search", "weather_report", "computer_settings", "youtube_video",
    "reminder", "memory", "system_status", "browser_control", "file_controller",
    "live_info", "spotify_controller",
)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


def _words(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall((text or "").lower()) if w not in _STOPWORDS}


class OllamaProvider(Provider):
    name = "ollama"

    _start_lock = threading.Lock()
    _start_attempted = False
    _cache_lock = threading.Lock()
    _tags: tuple[float, set[str]] = (0.0, set())
    _capabilities: dict[str, set[str]] = {}

    def __init__(self):
        self.last_model: str = ""
        self.last_stats: dict = {}

    # ── configuration ──────────────────────────────────────────────────────
    @property
    def default_model(self) -> str:
        return os.getenv("OLLAMA_MODEL", "").strip() or "qwen3:4b-instruct"

    @property
    def base_url(self) -> str:
        url = (os.getenv("OLLAMA_URL") or os.getenv("OLLAMA_HOST") or "").strip()
        if not url:
            return "http://127.0.0.1:11434"
        if not url.startswith(("http://", "https://")):
            url = "http://" + url
        return url.rstrip("/")

    # ── availability ───────────────────────────────────────────────────────
    def _fetch_tags(self, timeout: float = 1.5) -> set[str] | None:
        try:
            r = requests.get(f"{self.base_url}/api/tags", timeout=timeout)
            if r.status_code != 200:
                return None
        except requests.RequestException:
            return None
        names = set()
        for item in r.json().get("models") or []:
            for key in ("name", "model"):
                if item.get(key):
                    names.add(item[key])
        with self._cache_lock:
            OllamaProvider._tags = (time.monotonic(), names)
        return names

    def _installed_models(self) -> set[str] | None:
        stamp, names = OllamaProvider._tags
        if names and time.monotonic() - stamp < 30:
            return names
        return self._fetch_tags()

    def _try_autostart(self) -> bool:
        if os.getenv("OLLAMA_AUTOSTART", "1").strip().lower() in ("0", "false", "no"):
            return False
        with self._start_lock:
            if OllamaProvider._start_attempted:
                return False
            OllamaProvider._start_attempted = True
            exe = os.getenv("OLLAMA_EXE", "").strip() or shutil.which("ollama")
            if not exe:
                local = Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
                exe = str(local) if local.is_file() else None
            if not exe:
                return False
            try:
                subprocess.Popen(
                    [exe, "serve"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError:
                return False
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self._fetch_tags(timeout=1.0) is not None:
                return True
            time.sleep(0.5)
        return False

    def _has_model(self, names: set[str], model: str) -> bool:
        return model in names or (":" not in model and f"{model}:latest" in names)

    def available(self) -> bool:
        names = self._installed_models()
        if names is None and self._try_autostart():
            names = self._installed_models()
        if names is None:
            return False
        if not self._has_model(names, self.default_model):
            log.info("Ollama is running but %s is not installed; run: ollama pull %s",
                     self.default_model, self.default_model)
            return False
        return True

    def capabilities(self, model: str) -> set[str]:
        with self._cache_lock:
            cached = OllamaProvider._capabilities.get(model)
        if cached is not None:
            return cached
        caps: set[str] = set()
        try:
            r = requests.post(f"{self.base_url}/api/show", json={"model": model}, timeout=5)
            if r.ok:
                caps = set(r.json().get("capabilities") or [])
        except requests.RequestException:
            pass
        with self._cache_lock:
            OllamaProvider._capabilities[model] = caps
        return caps

    # ── requests ───────────────────────────────────────────────────────────
    def _chat_request(self, messages: list, model: str, max_tokens: int,
                      temperature: float, tools: list | None = None) -> dict:
        model = model or self.default_model
        body = {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "30m"),
            "options": {
                "num_ctx": _env_int("OLLAMA_NUM_CTX", 8192),
                "num_predict": max_tokens,
                "temperature": temperature,
            },
        }
        if "thinking" in self.capabilities(model):
            body["think"] = False  # voice replies: answer directly, no reasoning dump
        if tools:
            body["tools"] = tools
        r = requests.post(f"{self.base_url}/api/chat", json=body,
                          timeout=_env_int("OLLAMA_TIMEOUT", 240))
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama {r.status_code}: {r.text[:200]}")
        data = r.json()
        self.last_model = model
        self.last_stats = {
            "prompt_tokens": data.get("prompt_eval_count"),
            "output_tokens": data.get("eval_count"),
            "seconds": round((data.get("total_duration") or 0) / 1e9, 1),
            "load_s": round((data.get("load_duration") or 0) / 1e9, 1),
            "prompt_s": round((data.get("prompt_eval_duration") or 0) / 1e9, 1),
            "generate_s": round((data.get("eval_duration") or 0) / 1e9, 1),
        }
        return data.get("message") or {}

    def _generate(self, prompt, system, model, max_tokens, temperature) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return self.chat(messages, model=model, max_tokens=max_tokens,
                         temperature=temperature)

    def chat(self, messages, model=None, max_tokens=1500, temperature=0.4) -> str:
        message = self._chat_request(self._to_ollama(messages), model, max_tokens, temperature)
        text = _THINK_RE.sub("", str(message.get("content") or "")).strip()
        if not text:
            raise ValueError("Ollama returned an empty response")
        return text

    def chat_with_tools(self, messages, tools, model=None, max_tokens=2000,
                        temperature=0.25) -> dict:
        """Run one tool-aware turn. Returns an OpenAI-shaped assistant message."""
        selected = self.select_tools(messages, tools)
        message = self._chat_request(self._to_ollama(messages), model, max_tokens,
                                     temperature, tools=selected)
        calls = []
        for index, call in enumerate(message.get("tool_calls") or []):
            function = call.get("function") or {}
            args = function.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            calls.append({
                "id": call.get("id") or f"ollama-call-{int(time.time() * 1000)}-{index}",
                "type": "function",
                "function": {"name": function.get("name", ""),
                             "arguments": json.dumps(args)},
            })
        content = _THINK_RE.sub("", str(message.get("content") or "")).strip()
        if not content and not calls:
            raise ValueError("Ollama returned neither text nor tool calls")
        result = {"role": "assistant", "content": content}
        if calls:
            result["tool_calls"] = calls
        return result

    # ── helpers ────────────────────────────────────────────────────────────
    @staticmethod
    def _to_ollama(messages: list) -> list:
        """Convert OpenAI-style history to Ollama's native chat format."""
        call_names: dict[str, str] = {}
        out = []
        for m in messages or []:
            role = m.get("role", "user")
            content = m.get("content")
            if isinstance(content, list):
                content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
            item = {"role": role, "content": str(content or "")}
            if role == "assistant" and m.get("tool_calls"):
                calls = []
                for call in m["tool_calls"]:
                    function = call.get("function") or {}
                    args = function.get("arguments") or {}
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except json.JSONDecodeError:
                            args = {}
                    name = function.get("name", "")
                    if call.get("id"):
                        call_names[call["id"]] = name
                    calls.append({"function": {"name": name, "arguments": args}})
                item["tool_calls"] = calls
            elif role == "tool":
                name = m.get("name") or call_names.get(m.get("tool_call_id", ""), "")
                if name:
                    item["tool_name"] = name
                # A CPU reads roughly 50-80 tokens a second; a full web page as
                # a tool result would add minutes. Keep the useful start.
                limit = _env_int("OLLAMA_TOOL_RESULT_CHARS", 2500)
                if len(item["content"]) > limit:
                    item["content"] = item["content"][:limit] + " ...(trimmed)"
            out.append(item)
        return OllamaProvider._stable_prefix(out)

    @staticmethod
    def _stable_prefix(messages: list) -> list:
        """Keep only the first system message as the system prompt.

        Later system messages (recent chat, the active window) change every turn.
        Left in the system section they would invalidate Ollama's prompt cache,
        so they are moved into the next user message instead.
        """
        out, pending = [], []
        limit = _env_int("OLLAMA_CONTEXT_CHARS", 1200)
        if messages and messages[0]["role"] == "system":
            # On a CPU each spoken word costs about a quarter of a second to
            # generate, so the local model keeps answers short by default.
            messages = [dict(messages[0], content=messages[0]["content"] + _BRIEF)] + messages[1:]
        for index, m in enumerate(messages):
            if m["role"] == "system" and index > 0:
                pending.append(m["content"])
                continue
            if pending and m["role"] == "user":
                context = "\n".join(pending)
                if len(context) > limit:
                    context = "..." + context[-limit:]  # most recent turns matter most
                m = dict(m, content="Context:\n" + context + "\n\nUser: " + m["content"])
                pending = []
            out.append(m)
        if pending:
            out.append({"role": "user", "content": "Context:\n" + "\n".join(pending)})
        return out

    @staticmethod
    def select_tools(messages: list, tools: list | None) -> list | None:
        """Send a small local model a stable core of tools plus a few relevant extras.

        On a CPU, prompt processing dominates reply time. Ollama reuses its cache
        for the longest unchanged start of the prompt, so the core tools (and
        their order) never change between requests; only up to OLLAMA_EXTRA_TOOLS
        tools that match the request are appended after them. Measured on this
        PC: an unchanged prompt answers in about 4 s instead of 16-27 s.
        """
        if not tools or _env_int("OLLAMA_MAX_TOOLS", 8) <= 0:
            return tools
        core_names = [n.strip() for n in os.getenv("OLLAMA_CORE_TOOLS", ",".join(_CORE_TOOLS)).split(",") if n.strip()]
        by_name = {(t.get("function") or {}).get("name"): t for t in tools}
        core = [by_name[n] for n in core_names if n in by_name]

        query = ""
        for m in reversed(messages or []):
            if m.get("role") == "user":
                query = str(m.get("content") or "")
                break
        wanted = _words(query)

        def score(tool) -> float:
            fn = tool.get("function") or {}
            name_words = set(fn.get("name", "").lower().split("_"))
            return 3.0 * len(wanted & name_words) + len(wanted & _words(fn.get("description", "")))

        extras = sorted((t for t in tools if t not in core and score(t) >= 2),
                        key=score, reverse=True)[:_env_int("OLLAMA_EXTRA_TOOLS", 3)]
        return [OllamaProvider._compact(t) for t in core + extras]

    @staticmethod
    def _compact(tool: dict, limit: int = 240) -> dict:
        """Shorten descriptions so each schema costs fewer prompt tokens."""
        def shorten(text: str, size: int) -> str:
            text = " ".join(str(text or "").split())
            return text if len(text) <= size else text[:size].rsplit(" ", 1)[0] + "..."

        def walk(value):
            if isinstance(value, list):
                return [walk(v) for v in value]
            if not isinstance(value, dict):
                return value
            return {k: (shorten(v, 120) if k == "description" and isinstance(v, str) else walk(v))
                    for k, v in value.items()}

        fn = dict(tool.get("function") or {})
        fn["description"] = shorten(fn.get("description", ""), limit)
        if "parameters" in fn:
            fn["parameters"] = walk(fn["parameters"])
        return {**tool, "function": fn}
