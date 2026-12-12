"""Vision with fallback: describe screenshots and photos through the first provider that answers.

Live screen mode, "look at my screen" and image questions used Gemini only, so
whenever Gemini's free quota ran out they failed with a vision error. This
router tries providers in VISION_PROVIDER_ORDER (all keys live in the ignored .env):

    gemini      GEMINI_API_KEY                (free tier; model GEMINI_VISION_MODEL or GEMINI_MODEL)
    openrouter  OPENROUTER_API_KEY            (free model OPENROUTER_VISION_MODEL,
                                               default google/gemma-4-26b-a4b-it:free)
    groq        GROQ_API_KEY                  (free tier; GROQ_VISION_MODEL,
                                               default meta-llama/llama-4-scout-17b-16e-instruct)
    custom      VISION_API_KEY + VISION_BASE_URL + VISION_MODEL
                                              (any OpenAI-compatible vision API)
    ollama      local model OLLAMA_VISION_MODEL (default llava), offline but slow on a CPU

A provider that fails with a rate limit or auth error is skipped for 10 minutes.
"""
from __future__ import annotations

import base64
import io
import os
import threading
import time

import requests

DEFAULT_ORDER = "gemini,openrouter,groq,custom,ollama"
_cooldown: dict[str, float] = {}
_lock = threading.Lock()
last_provider = ""


def _shrink(image_b64: str, mime: str, max_side: int = 1280) -> tuple[str, str]:
    """Downscale big screenshots: faster uploads and fewer image tokens."""
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(base64.b64decode(image_b64)))
        if max(img.size) <= max_side and mime == "image/jpeg":
            return image_b64, mime
        img = img.convert("RGB")
        img.thumbnail((max_side, max_side))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=78)
        return base64.b64encode(out.getvalue()).decode("ascii"), "image/jpeg"
    except Exception:
        return image_b64, mime


def _openai_compatible(base_url: str, key: str, model: str, prompt: str,
                       image_b64: str, mime: str, extra_headers: dict | None = None) -> str:
    r = requests.post(
        base_url.rstrip("/") + "/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 **(extra_headers or {})},
        json={"model": model, "max_tokens": 600, "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
        ]}]},
        timeout=(10, 90),
    )
    if r.status_code >= 400:
        raise RuntimeError(f"{r.status_code}: {r.text[:200]}")
    content = ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content")
    if isinstance(content, list):
        content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    if not content or not str(content).strip():
        raise RuntimeError("empty vision answer")
    return str(content).strip()


def _gemini(prompt, image_b64, mime):
    from core.providers.gemini import GeminiProvider
    return GeminiProvider().vision(prompt, image_b64, mime)


def _gemini_fast(prompt, image_b64, mime):
    from core.providers.gemini import GeminiProvider
    model = os.getenv("TASK_AGENT_MODEL", "").strip()
    return GeminiProvider().vision(prompt, image_b64, mime, max_tokens=1200, fast=True, model=model)


def _openrouter(prompt, image_b64, mime):
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise LookupError("OPENROUTER_API_KEY not set")
    return _openai_compatible(os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"), key,
                              os.getenv("OPENROUTER_VISION_MODEL", "google/gemma-4-26b-a4b-it:free"),
                              prompt, image_b64, mime, {"X-Title": "IRA"})


def _groq(prompt, image_b64, mime):
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        raise LookupError("GROQ_API_KEY not set")
    return _openai_compatible("https://api.groq.com/openai/v1", key,
                              os.getenv("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct"),
                              prompt, image_b64, mime)


def _custom(prompt, image_b64, mime):
    key, base, model = (os.getenv(n, "").strip() for n in ("VISION_API_KEY", "VISION_BASE_URL", "VISION_MODEL"))
    if not (key and base and model):
        raise LookupError("VISION_API_KEY, VISION_BASE_URL and VISION_MODEL not all set")
    return _openai_compatible(base, key, model, prompt, image_b64, mime)


def _ollama(prompt, image_b64, mime):
    from core.providers.ollama import OllamaProvider
    provider = OllamaProvider()
    model = os.getenv("OLLAMA_VISION_MODEL", "llava").strip()
    names = provider._installed_models()
    if names is None or not provider._has_model(names, model):
        raise LookupError(f"Ollama vision model {model} not installed")
    r = requests.post(f"{provider.base_url}/api/chat", json={
        "model": model, "stream": False, "keep_alive": 0,  # unload right away: RAM is tight
        "messages": [{"role": "user", "content": prompt, "images": [image_b64]}],
        "options": {"num_predict": 200},
    }, timeout=300)
    r.raise_for_status()
    answer = ((r.json().get("message") or {}).get("content") or "").strip()
    if not answer:
        raise RuntimeError("empty vision answer")
    return answer


_PROVIDERS = {"gemini": _gemini, "openrouter": _openrouter, "groq": _groq,
              "custom": _custom, "ollama": _ollama}


def describe(prompt: str, image_b64: str, mime: str = "image/jpeg", *,
             skip: tuple[str, ...] = (), fast: bool = False) -> str:
    """Answer a question about an image; raises RuntimeError listing every failure.

    skip: providers not to try (the computer-control agent skips the local Ollama
    model, which takes minutes per screenshot on a CPU). fast: Gemini answers
    without "thinking" and in JSON, for quick action planning."""
    global last_provider
    image_b64, mime = _shrink(image_b64, mime)
    order = [n.strip().lower() for n in os.getenv("VISION_PROVIDER_ORDER", DEFAULT_ORDER).split(",")
             if n.strip().lower() in _PROVIDERS and n.strip().lower() not in skip]
    errors = []
    for name in order:
        with _lock:
            if _cooldown.get(name, 0) > time.monotonic():
                continue
        try:
            if name == "gemini" and fast:
                answer = _gemini_fast(prompt, image_b64, mime)
            else:
                answer = _PROVIDERS[name](prompt or "Describe this image.", image_b64, mime)
            last_provider = name
            return answer
        except LookupError as exc:          # not configured: skip quietly
            errors.append(f"{name}: {exc}")
        except Exception as exc:
            text = str(exc)
            if any(code in text for code in ("429", "401", "402", "403", "RESOURCE_EXHAUSTED")):
                with _lock:
                    _cooldown[name] = time.monotonic() + 600
            errors.append(f"{name}: {text[:160]}")
    raise RuntimeError("no vision provider answered (" + "; ".join(errors) + ")")


def status() -> dict:
    """Which vision providers are configured (for health checks)."""
    configured = {
        "gemini": bool(os.getenv("GEMINI_API_KEY")),
        "openrouter": bool(os.getenv("OPENROUTER_API_KEY")),
        "groq": bool(os.getenv("GROQ_API_KEY")),
        "custom": all(os.getenv(n) for n in ("VISION_API_KEY", "VISION_BASE_URL", "VISION_MODEL")),
        "ollama": True,
    }
    return {"order": os.getenv("VISION_PROVIDER_ORDER", DEFAULT_ORDER), "configured": configured,
            "cooling_down": [n for n, t in _cooldown.items() if t > time.monotonic()]}
