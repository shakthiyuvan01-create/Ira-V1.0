"""Xkiro OpenAI-compatible chat provider used after Gemini."""
import os
import requests

from .base import Provider

DEFAULT_BASE_URL = "https://api.xkiro.com/v1"
# Free-tier, tool-capable model on Xkiro (see GET /v1/models).
DEFAULT_MODEL = "cohere/command-a"


def _base_url() -> str:
    """Return the OpenAI-style base URL, tolerating a pasted full endpoint."""
    url = os.getenv("XKIRO_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/")
    if url.endswith("/chat/completions"):
        url = url[: -len("/chat/completions")]
    return url or DEFAULT_BASE_URL


def _post(payload: dict, key: str, timeout: int) -> dict:
    """POST a chat completion and raise a readable error on failure."""
    response = requests.post(
        f"{_base_url()}/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json=payload,
        timeout=timeout,
    )
    if not response.ok:
        try:
            detail = response.json().get("error", {}).get("message", "")
        except ValueError:
            detail = ""
        raise RuntimeError(
            f"Xkiro HTTP {response.status_code}: {detail or response.reason}"
        )
    return response.json()


class XkiroProvider(Provider):
    name = "xkiro"

    @property
    def default_model(self):
        return os.getenv("XKIRO_MODEL", "").strip() or DEFAULT_MODEL

    def available(self) -> bool:
        return bool(os.getenv("XKIRO_API_KEY", "").strip())

    def _generate(self, prompt, system, model, max_tokens, temperature) -> str:
        key = os.getenv("XKIRO_API_KEY", "").strip()
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        selected_model = model or self.default_model
        if "/" not in selected_model:
            # Bare ids from other providers (gpt-*, gemini-*, qwen3:*) aren't Xkiro ids.
            selected_model = self.default_model
        data = _post(
            {"model": selected_model, "messages": messages,
             "max_tokens": max_tokens, "temperature": temperature},
            key, timeout=30,
        )
        content = data["choices"][0]["message"].get("content")
        if not content:
            raise ValueError("Xkiro returned an empty response.")
        return content.strip()

    def chat_with_tools(self, messages, tools, model=None, max_tokens=2000,
                        temperature=0.4):
        """Send OpenAI-compatible function tools to Xkiro and return its response."""
        key = os.getenv("XKIRO_API_KEY", "").strip()
        if not key:
            raise RuntimeError("XKIRO_API_KEY is not configured")
        data = _post(
            {
                "model": model or self.default_model,
                "messages": messages,
                "tools": tools,
                "tool_choice": "auto",
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            key, timeout=45,
        )
        choices = data.get("choices") or []
        if not choices:
            raise ValueError("Xkiro returned no chat choices.")
        return choices[0].get("message") or {}
