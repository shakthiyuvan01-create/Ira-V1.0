"""providers/gemini.py -- Google Gemini text provider (NOT the Live Audio API)."""
import os
import requests
from .base import Provider


class GeminiProvider(Provider):
    name = "gemini"

    @property
    def default_model(self):
        return os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    def available(self) -> bool:
        # Try IRA's config/api_keys.json first, then env var
        key = os.getenv("GEMINI_API_KEY", "")
        if not key:
            try:
                import json
                config_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "config", "api_keys.json"
                )
                if os.path.exists(config_path):
                    with open(config_path) as f:
                        data = json.load(f)
                        key = data.get("gemini_api_key", "")
                        if key:
                            os.environ["GEMINI_API_KEY"] = key
            except Exception:
                pass
        return bool(key)

    def _generate(self, prompt, system, model, max_tokens, temperature) -> str:
        if not model or model.startswith(("gpt", "o1", "o3")):
            model = self.default_model
        key = os.getenv("GEMINI_API_KEY", "")
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               + model + ":generateContent?key=" + key)
        contents = [{"parts": [{"text": (system + "\n\n" + prompt) if system else prompt}]}]
        r = requests.post(
            url,
            json={"contents": contents,
                  "generationConfig": {"maxOutputTokens": max_tokens,
                                       "temperature": temperature}},
            timeout=8,
        )
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()

    def vision(self, prompt: str, image_b64: str, mime: str = "image/jpeg",
               max_tokens: int = 900, *, fast: bool = False, model: str = "") -> str:
        """Analyze an image using Gemini vision capabilities.

        Accepts either the documented form vision(prompt, image_b64, mime)
        or a content-parts list as the first arg, e.g.
        vision([{"mime_type": ..., "data": ...}], prompt_text). A wrong call
        shape is normalised here instead of producing a silent 400 upstream.
        """
        if not self.available():
            raise RuntimeError("Gemini API key is not configured")
        key = os.getenv("GEMINI_API_KEY", "")
        # Normalise: tolerate a parts-list passed as the first argument.
        if isinstance(prompt, (list, tuple)):
            parts_list = list(prompt)
            prompt_text = image_b64 if isinstance(image_b64, str) else ""
            image_b64 = ""
            mime_type = mime
            for p in parts_list:
                if isinstance(p, dict) and p.get("data"):
                    image_b64 = p["data"]
                    mime_type = p.get("mime_type") or mime
                    break
            prompt = prompt_text or "Describe this image in detail."
            mime = mime_type
        if not image_b64:
            raise ValueError("vision() called without image data")
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               + (model or self.default_model) + ":generateContent")
        config = {"maxOutputTokens": max_tokens}
        if fast:
            # Computer-control planning: no hidden "thinking" (on 2.5 Flash it adds
            # 5-20 s per call and eats the output budget, which left replies empty)
            # and a JSON-only answer so nothing has to be fished out of prose.
            config.update({"temperature": 0.1, "responseMimeType": "application/json",
                           "thinkingConfig": {"thinkingBudget": 0}})
        r = requests.post(url, json={"contents": [{"parts": [
            {"text": prompt or "Describe this image in detail."},
            {"inline_data": {"mime_type": mime, "data": image_b64}}]}],
            "generationConfig": config},
            headers={"x-goog-api-key": key}, timeout=(8, 30) if fast else (10, 45))
        if fast and r.status_code == 400 and "thinking" in r.text.lower():
            # A model without a thinking switch (e.g. 2.0 Flash): ask again without it.
            config.pop("thinkingConfig", None)
            r = requests.post(url, json={"contents": [{"parts": [
                {"text": prompt}, {"inline_data": {"mime_type": mime, "data": image_b64}}]}],
                "generationConfig": config}, headers={"x-goog-api-key": key}, timeout=(8, 30))
        r.raise_for_status()
        payload = r.json()
        try:
            parts = payload["candidates"][0]["content"]["parts"]
            answer = " ".join(str(part.get("text", "")) for part in parts if part.get("text"))
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("Gemini returned no usable vision response") from exc
        if not answer.strip():
            raise RuntimeError("Gemini returned an empty vision response")
        return answer.strip()
