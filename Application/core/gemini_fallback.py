"""Keep Gemini-only features working when Gemini is busy or out of quota.

About a dozen of IRA's actions (file processor, web search summaries, project
review, coding helpers, YouTube summaries, flight parsing, ...) call the Gemini
SDK directly. When Gemini answers 429 (quota) or 503 (overloaded) they used to
fail outright. This wraps the SDK's generate_content once at startup: a
text-only request that fails that way is answered by IRA's provider chain
(AI_PROVIDER_ORDER) instead. Requests with images, audio or tools still need
Gemini and fail as before.
"""
from __future__ import annotations

import threading

_installed = False
_lock = threading.Lock()
_RETRYABLE = ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "quota", "overloaded", "high demand")


class _FallbackResponse:
    def __init__(self, text: str, provider: str):
        self.text = text
        self.provider = provider
        self.candidates = []
        self.function_calls = None


def _text_only(contents) -> str | None:
    """The prompt text if `contents` holds only text, else None."""
    if isinstance(contents, str):
        return contents
    if isinstance(contents, (list, tuple)):
        texts = []
        for part in contents:
            if isinstance(part, str):
                texts.append(part)
            elif isinstance(part, dict) and set(part) <= {"role", "parts", "text"}:
                for p in part.get("parts", [part]):
                    if isinstance(p, dict) and set(p) == {"text"}:
                        texts.append(p["text"])
                    elif isinstance(p, str):
                        texts.append(p)
                    else:
                        return None
            else:
                return None
        return "\n\n".join(texts) if texts else None
    return None


def _system_and_tools(config) -> tuple[str, bool]:
    if config is None:
        return "", False
    get = config.get if isinstance(config, dict) else (lambda k, d=None: getattr(config, k, d))
    system = get("system_instruction", "") or ""
    if not isinstance(system, str):
        system = str(getattr(system, "text", "") or "")
    return system, bool(get("tools", None))


def _fallback(error: Exception, contents, config):
    prompt = _text_only(contents)
    system, has_tools = _system_and_tools(config)
    if prompt is None or has_tools or not any(m in str(error) for m in _RETRYABLE):
        raise error
    from core.providers import AI
    answer = AI.generate(prompt, system=system, max_tokens=2500)
    if not answer or answer.startswith("[AI error"):
        raise error
    print(f"[Gemini fallback] answered by {AI.last_used} after: {str(error)[:80]}")
    return _FallbackResponse(answer, AI.last_used or "")


def install() -> bool:
    """Wrap google.genai's sync and async generate_content (idempotent)."""
    global _installed
    with _lock:
        if _installed:
            return True
        try:
            from google.genai import models
        except Exception:
            return False
        sync_original = models.Models.generate_content
        async_original = models.AsyncModels.generate_content

        def generate_content(self, *, model, contents, config=None, **kwargs):
            try:
                return sync_original(self, model=model, contents=contents, config=config, **kwargs)
            except Exception as error:
                return _fallback(error, contents, config)

        async def async_generate_content(self, *, model, contents, config=None, **kwargs):
            try:
                return await async_original(self, model=model, contents=contents, config=config, **kwargs)
            except Exception as error:
                import asyncio
                return await asyncio.to_thread(_fallback, error, contents, config)

        models.Models.generate_content = generate_content
        models.AsyncModels.generate_content = async_generate_content
        _installed = True
        return True
