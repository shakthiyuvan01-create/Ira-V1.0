"""OpenRouter OpenAI-compatible text and tool-calling provider."""
from __future__ import annotations

import os
import requests

from .base import Provider


class OpenRouterProvider(Provider):
    name = "openrouter"

    @property
    def default_model(self):
        return os.getenv("OPENROUTER_MODEL", "").strip()

    def available(self) -> bool:
        return bool(
            os.getenv("OPENROUTER_API_KEY", "").strip()
            and self.default_model
            and "embed" not in self.default_model.lower()
        )

    def _chat_complete(self, messages, model=None, max_tokens=1500,
                       temperature=0.4, tools=None):
        key = os.getenv("OPENROUTER_API_KEY", "").strip()
        selected_model = (model or "").strip()
        if not selected_model or selected_model.startswith(("gemini-", "gpt-", "o1", "o3")):
            selected_model = self.default_model
        selected_model = selected_model.strip()
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY is not configured")
        if not selected_model:
            raise RuntimeError("OPENROUTER_MODEL must name a chat-capable model")
        if "embed" in selected_model.lower():
            raise RuntimeError(
                f"{selected_model} is an embedding model, not a chat model. "
                "Choose a chat-capable OpenRouter model for OPENROUTER_MODEL."
            )

        base_url = os.getenv(
            "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
        ).rstrip("/")
        body = {
            "model": selected_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        response = requests.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "http://localhost",
                "X-Title": "IRA",
            },
            json=body,
            timeout=45,
        )
        response.raise_for_status()
        choices = response.json().get("choices") or []
        if not choices:
            raise ValueError("OpenRouter returned no chat choices")
        return choices[0].get("message") or {}

    def chat_with_tools(self, messages, tools, model=None, max_tokens=2000,
                        temperature=0.4):
        return self._chat_complete(
            messages, model=model, max_tokens=max_tokens,
            temperature=temperature, tools=tools,
        )

    def chat(self, messages, model=None, max_tokens=1500, temperature=0.4):
        result = self._chat_complete(
            messages, model=model, max_tokens=max_tokens,
            temperature=temperature,
        )
        content = result.get("content")
        if not content:
            raise ValueError("OpenRouter returned an empty response")
        return content.strip() if isinstance(content, str) else str(content)

    def _generate(self, prompt, system, model, max_tokens, temperature) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        result = self._chat_complete(
            messages, model=model, max_tokens=max_tokens,
            temperature=temperature,
        )
        content = result.get("content")
        if not content:
            raise ValueError("OpenRouter returned an empty response")
        return content.strip() if isinstance(content, str) else str(content)
