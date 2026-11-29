"""Lazy local GGUF fallback served through llama.cpp's llama-server."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import requests

from .base import Provider


class LocalGGUFProvider(Provider):
    name = "local_gguf"
    _lock = threading.Lock()
    _process = None

    @property
    def default_model(self):
        return os.getenv("HF_GGUF_MODEL", "../Runtime/Meta-Llama-3.1-8B-Instruct-Q8_0.gguf")

    @property
    def base_url(self):
        return os.getenv("HF_GGUF_BASE_URL", "http://127.0.0.1:8081").rstrip("/")

    def _model_path(self) -> Path:
        candidate = Path(self.default_model)
        if not candidate.is_absolute():
            candidate = Path(__file__).resolve().parents[2] / candidate
        return candidate

    def available(self) -> bool:
        try:
            if requests.get(f"{self.base_url}/health", timeout=1).ok:
                return True
        except requests.RequestException:
            pass

        with self._lock:
            try:
                if requests.get(f"{self.base_url}/health", timeout=1).ok:
                    return True
            except requests.RequestException:
                pass

            executable = os.getenv("LLAMA_SERVER_PATH") or shutil.which("llama-server")
            model = self._model_path()
            if not executable or not model.is_file():
                return False
            port = self.base_url.rsplit(":", 1)[-1]
            try:
                launch_args = [
                    executable, "--model", str(model), "--jinja", "--host", "127.0.0.1",
                    "--port", port, "--ctx-size", os.getenv("HF_GGUF_CTX_SIZE", "4096"),
                ]
                device = os.getenv("HF_GGUF_DEVICE", "none").strip()
                if device.lower() == "none":
                    launch_args.extend(["--device", "none", "--n-gpu-layers", "0"])
                elif device:
                    launch_args.extend(["--device", device])
                self.__class__._process = subprocess.Popen(
                    launch_args,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError:
                return False

            deadline = time.monotonic() + int(os.getenv("HF_GGUF_STARTUP_TIMEOUT", "180"))
            while time.monotonic() < deadline:
                if self.__class__._process.poll() is not None:
                    return False
                try:
                    if requests.get(f"{self.base_url}/health", timeout=2).ok:
                        return True
                except requests.RequestException:
                    pass
                time.sleep(1)
            return False

    def _generate(self, prompt, system, model, max_tokens, temperature) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        response = requests.post(
            f"{self.base_url}/v1/chat/completions",
            json={"model": model or self.default_model, "messages": messages,
                  "max_tokens": max_tokens, "temperature": temperature},
            timeout=180,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        if not content:
            raise ValueError("Local GGUF model returned an empty response.")
        return content.strip()

    def chat_with_tools(self, messages, tools, model=None, max_tokens=2000,
                        temperature=0.25):
        """Use llama.cpp's OpenAI-compatible function-calling endpoint."""
        if not self.available():
            raise RuntimeError("Local llama-server is not ready on the configured endpoint")
        response = requests.post(
            f"{self.base_url}/v1/chat/completions",
            json={"model": model or self.default_model, "messages": messages,
                  "tools": tools, "tool_choice": "auto", "max_tokens": max_tokens,
                  "temperature": temperature},
            timeout=180,
        )
        response.raise_for_status()
        choices = response.json().get("choices") or []
        if not choices:
            raise ValueError("llama-server returned no chat choices")
        message = choices[0].get("message") or {}
        if not message.get("content") and not message.get("tool_calls"):
            raise ValueError("Local GGUF model returned neither text nor tool calls")
        return message

