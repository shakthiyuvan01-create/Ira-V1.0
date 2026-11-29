"""
core/llm_client.py — Text-helper LLM client with automatic provider fallback
and performance optimizations (caching, warmup).

Routing model:
  * General conversation (the live voice loop in main.py) → Google Gemini.
  * CODING tasks (code_helper, dev_agent)               → Nara → Bluesminds
                                                            → Gemini (safety net).

This module powers the CODING calls only.  It is NOT used by the main
live-voice loop — that runs on Google Gemini's native-audio Live API, a
Gemini-only protocol that cannot be served by an OpenAI-compatible router.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Generator



def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR    = _get_base_dir()
CONFIG_PATH = BASE_DIR / "core" / "config" / "api_keys.json"

_DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"

# Matches a sentence boundary: [.!?] followed by whitespace, or a blank line.
_SENT_END = re.compile(r'(?<=[.!?])\s+|(?<=\n)\s*\n')


def _load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _is_placeholder(value: str) -> bool:
    """True if a config value is empty or still an unfilled placeholder."""
    if not value or not str(value).strip():
        return True
    v = str(value).strip().upper()
    markers = ("REPLACE_WITH", "YOUR_", "<", "…", "...", "****")
    return any(m in v for m in markers)


def _get_providers() -> list[dict]:
    """
    Return Gemini only; other configured helper providers are inactive.
    """
    cfg = _load_config()
    gem_key = os.getenv("GEMINI_API_KEY") or cfg.get("gemini_api_key")
    if not _is_placeholder(gem_key):
        return [{
            "name": "gemini",
            "type": "gemini",
            "api_key": gem_key,
            "model": os.getenv("GEMINI_MODEL")
                     or cfg.get("gemini_model")
                     or cfg.get("helper_gemini_fallback_model", _DEFAULT_GEMINI_MODEL),
        }]
    return []


def ensure_ollama_running(url: str, timeout: int = 15) -> bool:
    """
    Auto-launch 'ollama serve' if not running.
    Returns True if the LLM server is reachable.
    """
    health = f"{url}/api/tags"

    def _is_up() -> bool:
        try:
            return requests.get(health, timeout=3).status_code == 200
        except Exception:
            return False

    if _is_up():
        return True

    print("[LLM] Ollama not running — launching 'ollama serve'…")
    try:
        kwargs: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        subprocess.Popen(["ollama", "serve"], **kwargs)
    except FileNotFoundError:
        print("[LLM] 'ollama' command not found. Install Ollama from https://ollama.com")
        return False
    except Exception as e:
        print(f"[LLM] Could not launch Ollama: {e}")
        return False

    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(1.0)
        if _is_up():
            print("[LLM] Ollama started successfully.")
            return True

    print("[LLM] Ollama did not respond within the timeout.")
    return False


def warmup_model(provider: dict, system_prompt: str | None = None) -> bool:
    """
    Pre-load the model AND prime prefix cache if supported (Ollama).
    """
    name  = provider.get("name", "llm")
    model = provider.get("model", "")
    url   = provider.get("base_url", "").rstrip("/")

    print(f"[LLM] Warming up '{model}' ({name})…")

    messages: list[dict] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": "hi"})

    if "ollama" in url.lower() or name.lower() == "ollama":
        # Ollama-specific warmup with KV cache priming
        payload = {
            "model":      model,
            "messages":   messages,
            "stream":     False,
            "keep_alive": -1,
            "options":    {"num_predict": 1, "num_gpu": 99},
        }
        try:
            resp = requests.post(f"{url}/api/chat", json=payload, timeout=180)
            resp.raise_for_status()
            print(f"[LLM] '{model}' loaded and KV cache primed.")
            return True
        except Exception as e:
            print(f"[LLM] Warmup failed (non-fatal): {e}")
            return False
    else:
        # Generic OpenAI-compatible warmup
        payload = {
            "model":      model,
            "messages":   messages,
            "stream":     False,
            "max_tokens": 1,
        }
        try:
            resp = requests.post(f"{url}/chat/completions", json=payload, timeout=180)
            resp.raise_for_status()
            print(f"[LLM] '{model}' ready.")
            return True
        except Exception as e:
            print(f"[LLM] Warmup failed (non-fatal): {e}")
            return False


def _openai_chat(provider: dict, prompt: str, system: str | None, timeout: int) -> str:
    """One request to an OpenAI-compatible chat-completions endpoint."""
    url = provider["base_url"] + "/chat/completions"
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    headers = {
        "Authorization": f"Bearer {provider['api_key']}",
        "Content-Type":  "application/json",
    }
    payload = {
        "model":    provider["model"],
        "messages": messages,
        "stream":   False,
    }
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
        resp.raise_for_status()
    except requests.exceptions.ConnectionError:
        if "localhost" in url or "127.0.0.1" in url:
            base_url = provider["base_url"].replace("/v1", "").rstrip("/")
            if ensure_ollama_running(base_url):
                resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
                resp.raise_for_status()
            else:
                raise
        else:
            raise

    data   = resp.json()
    choice = (data.get("choices") or [{}])[0]
    text   = (choice.get("message", {}).get("content") or "").strip()
    if not text:
        raise ValueError(f"{provider['name']} returned an empty response.")
    return text


def _gemini_chat(provider: dict, prompt: str, system: str | None, timeout: int) -> str:
    """One request to Google Gemini (safety-net provider)."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=provider["api_key"])
    config = types.GenerateContentConfig(system_instruction=system) if system else None
    resp   = client.models.generate_content(
        model=provider["model"],
        contents=prompt,
        config=config,
    )
    text = (getattr(resp, "text", "") or "").strip()
    if not text:
        raise ValueError("Gemini returned an empty response.")
    return text


def chat(prompt: str, system: str | None = None, timeout: int = 120) -> str:
    """
    Generate text, trying each configured provider in order until one succeeds.
    """
    # Try new multi-provider system first (if available)
    try:
        from core.providers import AI
        out = AI.generate(prompt, system=system or "", max_tokens=2000, temperature=0.3)
        if out and not out.startswith("[AI error"):
            return out
    except Exception:
        pass

    # Fall back to original provider chain
    providers = _get_providers()
    if not providers:
        raise RuntimeError(
            "No LLM providers configured. Add 'helper_llm_providers' and/or "
            "'gemini_api_key' to config/api_keys.json."
        )

    errors: list[str] = []
    for p in providers:
        try:
            if p["type"] == "openai":
                out = _openai_chat(p, prompt, system, timeout)
            else:
                out = _gemini_chat(p, prompt, system, timeout)
            if len(providers) > 1 and p is not providers[0]:
                print(f"[LLM] Served by fallback provider '{p['name']}'.")
            return out
        except Exception as e:
            msg = f"{p['name']}: {type(e).__name__}: {e}"
            errors.append(msg)
            print(f"[LLM] Provider '{p['name']}' failed — trying next. ({e})")

    raise RuntimeError("All LLM providers failed:\n  " + "\n  ".join(errors))


# ── Drop-in adapter for modules that expect a Gemini-style model object ──────────

class _Resp:
    """Mimics a Gemini response object: exposes `.text`."""
    def __init__(self, text: str):
        self.text = text


class _LLMModel:
    """
    Drop-in replacement for the tiny Gemini wrapper.
    """
    def __init__(self, system: str | None = None):
        self.system = system

    def generate_content(self, contents) -> _Resp:
        if isinstance(contents, str):
            prompt = contents
        elif isinstance(contents, (list, tuple)):
            prompt = "\n".join(str(c) for c in contents)
        else:
            prompt = str(contents)
        return _Resp(chat(prompt, system=self.system))


def make_model(system: str | None = None) -> _LLMModel:
    """Return a Gemini-style model object backed by the fallback chain."""
    return _LLMModel(system)
