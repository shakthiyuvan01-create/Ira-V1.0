"""providers/manager.py — ordered provider chain with fallback.

Key features:
  1. Try providers in AI_PROVIDER_ORDER (cloud and local Ollama alike)
  2. Remember which provider (and model) answered last
  3. Skip a failing provider briefly after errors

Usage:
    from core.providers import AI
    text = AI.generate("prompt", system="...")
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional

from .gemini import GeminiProvider
from .aimlapi import AimlapiProvider
from .xkiro import XkiroProvider
from .openrouter import OpenRouterProvider
from .local_gguf import LocalGGUFProvider
from .ollama import OllamaProvider

log = logging.getLogger("providers.manager")

# ── Circuit breaker ────────────────────────────────────────────────────────
_breaker: Dict[str, float] = {}
_breaker_lock = threading.Lock()
_BREAKER_COOLDOWN = 90       # normal failure
_BREAKER_LONG = 300          # 429/401/403/402


def _tripped(name: str) -> bool:
    return _breaker.get(name, 0) > time.time()


def _trip(name: str, err: str):
    cd = _BREAKER_LONG if any(c in err for c in ("429", "401", "402", "403")) else _BREAKER_COOLDOWN
    with _breaker_lock:
        _breaker[name] = time.time() + cd
    log.debug("tripped %s for %ss: %s", name, cd, err[:80])


def cooldown_provider(name: str, seconds: float):
    """Keep a provider out of the chain for a retry delay reported by its API."""
    with _breaker_lock:
        _breaker[name] = max(_breaker.get(name, 0), time.time() + max(1.0, seconds))


# ── Success cache ──────────────────────────────────────────────────────────
_success_cache: Dict[str, str] = {}
_success_lock = threading.Lock()


def _cached_provider(model: Optional[str]) -> Optional[str]:
    key = model or "__default__"
    with _success_lock:
        return _success_cache.get(key)


def _cache_success(model: Optional[str], provider: str):
    key = model or "__default__"
    with _success_lock:
        _success_cache[key] = provider


# ── Known providers; AI_PROVIDER_ORDER picks and orders them ─────────────
DEFAULT_ORDER = "gemini,aimlapi,xkiro,openrouter,ollama,local_gguf"

_ALL = {
    "gemini": GeminiProvider(),
    "aimlapi": AimlapiProvider(),
    "xkiro": XkiroProvider(),
    "openrouter": OpenRouterProvider(),
    "ollama": OllamaProvider(),
    "local_gguf": LocalGGUFProvider(),
}


def provider_order() -> list[str]:
    """Configured provider names, in order, limited to known providers."""
    order = os.getenv("AI_PROVIDER_ORDER", DEFAULT_ORDER)
    return [n.strip().lower() for n in order.split(",") if n.strip().lower() in _ALL]


def get_provider(name: str):
    """Shared provider instance by name, or None."""
    return _ALL.get((name or "").strip().lower())


def is_cooling_down(name: str) -> bool:
    return _tripped(name)

_RACE_TIMEOUT = 6  # max seconds to wait for the fastest provider

# ── Thread pool for parallel racing ────────────────────────────────────────
_race_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="provider_race")


class ProviderManager:
    """Fast provider manager with parallel racing & caching."""

    def __init__(self):
        self.chain = [_ALL[n] for n in provider_order()]
        self.last_used: Optional[str] = None
        self.last_model: Optional[str] = None
        self.last_errors: List[str] = []

    # ── public API ─────────────────────────────────────────────────────────

    def generate(self, prompt: str, system: str = "", model: str = None,
                 max_tokens: int = 1500, temperature: float = 0.3,
                 provider: str = None) -> str:
        """Fast generate — races available providers, caches success."""
        return self._fast_call("generate", prompt=prompt, system=system,
                               model=model, max_tokens=max_tokens,
                               temperature=temperature, provider=provider)

    def chat(self, messages: list, model: str = None, max_tokens: int = 1500,
             temperature: float = 0.4, provider: str = None) -> str:
        """Fast chat — races available providers, caches success."""
        return self._fast_call("chat", messages=messages, model=model,
                               max_tokens=max_tokens, temperature=temperature,
                               provider=provider)

    def generate_json(self, prompt: str, system: str = "", model: str = None,
                      max_tokens: int = 800, retries: int = 2) -> dict:
        """JSON generation with parse retry."""
        sys_p = (system + "\n\nReply with ONLY a valid JSON object. "
                 "No prose, no markdown fences.").strip()
        text = prompt
        import re as _re
        for attempt in range(retries + 1):
            raw = self.generate(text, system=sys_p, model=model,
                                max_tokens=max_tokens, temperature=0.1)
            m = _re.search(r"\{[\s\S]*\}", raw)
            if m:
                try:
                    return json.loads(m.group(0))
                except json.JSONDecodeError as e:
                    text = ("Your previous output was invalid JSON (%s). "
                            "Output the corrected JSON only:\n%s" % (e, m.group(0)[:2000]))
            else:
                text = prompt + "\n\nIMPORTANT: reply with ONLY the JSON object."
        return {}

    def draft_verify(self, prompt: str, system: str = "",
                     max_tokens: int = 2000) -> str:
        """Cheap-draft / big-verify pattern."""
        draft = self.generate(prompt, system=system,
                              model="gpt-4o-mini", max_tokens=max_tokens, temperature=0.4)
        if draft.startswith("[AI error"):
            return self.generate(prompt, system=system, model="gpt-4o",
                                 max_tokens=max_tokens, temperature=0.3)
        fixed = self.generate(
            "Review this draft against the original request. Fix factual "
            "errors, calculation mistakes and gaps. Output the corrected "
            "final version ONLY (no commentary).\n\nREQUEST:\n%s\n\nDRAFT:\n%s"
            % (prompt[:3000], draft[:12000]),
            system=system, model="gpt-4o", max_tokens=max_tokens, temperature=0.2)
        return fixed if not fixed.startswith("[AI error") else draft

    def status(self) -> dict:
        return {
            "chain": [p.name for p in self.chain],
            "available": {p.name: p.available() for p in self.chain},
            "circuit_open": {n: round(t - time.time()) for n, t in _breaker.items()
                             if t > time.time()},
            "last_used": self.last_used,
            "last_model": self.last_model,
            "success_cache": dict(_success_cache),
        }

    # ── Internal fast path ─────────────────────────────────────────────────

    def _fast_call(self, method: str, **kwargs) -> str:
        """Try providers sequentially — primary → secondary → fallback chain."""
        self.last_errors = []
        provider = kwargs.pop("provider", None)

        # If a specific provider is requested, just use it
        if provider and provider in _ALL:
            return self._try_single(_ALL[provider], method, kwargs)

        # Check providers only as reached; local GGUF startup stays lazy.
        for p in self.chain:
            if not p.available() or _tripped(p.name):
                continue
            result = self._try_single(p, method, kwargs)
            if result is not None:
                return result

        return "[AI error: all providers failed - " + "; ".join(self.last_errors[-3:]) + "]"

    def _build_candidates(self, model: Optional[str]) -> list:
        """Build ordered candidate list: cached -> available chain."""
        seen = set()
        candidates = []

        for p in self.chain:
            if p.name not in seen and p.available() and not _tripped(p.name):
                candidates.append(p)
                seen.add(p.name)

        return candidates

    def _race(self, providers: list, method: str, kwargs: dict) -> Optional[str]:
        """Run providers in parallel, return first successful result."""
        if not providers:
            return None

        futures = {}
        for p in providers:
            fut = _race_pool.submit(self._try_single, p, method, kwargs)
            futures[fut] = p

        deadline = time.time() + _RACE_TIMEOUT
        for fut in as_completed(futures, timeout=_RACE_TIMEOUT):
            p = futures[fut]
            try:
                result = fut.result(timeout=1)
                if result is not None:
                    for f in futures:
                        if not f.done():
                            f.cancel()
                    return result
            except TimeoutError:
                _trip(p.name, "timeout")
                self.last_errors.append(f"{p.name}: race timeout")
            except Exception as e:
                _trip(p.name, str(e))
                self.last_errors.append(f"{p.name}: {e}")

        return None

    def _try_single(self, provider, method: str, kwargs: dict) -> Optional[str]:
        """Try a single provider. Returns response string or None."""
        try:
            if not provider.available() or _tripped(provider.name):
                return None
            t0 = time.time()
            call_kwargs = self._filter_kwargs(provider, method, kwargs)
            if method == "generate":
                out = provider.generate(**call_kwargs)
            else:
                out = provider.chat(**call_kwargs)
            if out:
                latency = int((time.time() - t0) * 1000)
                self.last_used = provider.name
                self.last_model = (getattr(provider, "last_model", "")
                                   or call_kwargs.get("model") or provider.default_model)
                _cache_success(kwargs.get("model"), provider.name)
                return out
        except Exception as e:
            _trip(provider.name, str(e))
            self.last_errors.append(f"{provider.name}: {e}")
            log.debug("provider %s failed: %s", provider.name, e)
        return None

    def _filter_kwargs(self, provider, method: str, kwargs: dict) -> dict:
        if method == "generate":
            return {k: kwargs[k] for k in ("prompt", "system", "model", "max_tokens", "temperature")
                    if k in kwargs}
        return {k: kwargs[k] for k in ("messages", "model", "max_tokens", "temperature")
                if k in kwargs}


AI = ProviderManager()
