"""Adapters for image-caption providers used by the review UI."""

from __future__ import annotations

import base64
import hashlib
import logging
import os
from collections.abc import Sequence
from typing import Protocol
from urllib.parse import quote

import requests

from scripts.run_diagnostics import log_event, log_exception


logger = logging.getLogger(__name__)

class CaptionProvider(Protocol):
    name: str

    def list_models(self) -> list[str]: ...

    def generate(self, model: str, prompt: str, images: Sequence[tuple[str, bytes]] = ()) -> str: ...


class GeminiCaptionProvider:
    name = "Gemini"

    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise ValueError("Set GEMINI_API_KEY in scripts/instagram-import.env.")
        return {"x-goog-api-key": self.api_key}

    def list_models(self) -> list[str]:
        url = self.base_url + "/models"
        log_event(logger, "provider_request", provider=self.name, method="GET", endpoint=url, operation="list_models")
        try:
            response = requests.get(url, headers=self._headers(), timeout=10)
            log_event(logger, "provider_response", provider=self.name, operation="list_models",
                      status=response.status_code, body=response.text[:100000])
            response.raise_for_status()
        except Exception as error:
            log_exception(logger, "provider_list_models_failed", error)
            raise
        result = []
        configured = {model.strip().removeprefix("models/")
                      for model in os.getenv("GEMINI_VISION_MODELS", "").split(",") if model.strip()}
        excluded = ("-tts", "transcribe", "-image", "nano-banana", "computer-use", "robotics")
        for item in response.json().get("models", []):
            if "generateContent" not in item.get("supportedGenerationMethods", []):
                continue
            name = item.get("name", "")
            if name.startswith("models/"):
                name = name.removeprefix("models/")
            normalized = name.lower()
            if not (normalized.startswith("gemini-") or normalized.startswith("gemma-")):
                continue
            if any(token in normalized for token in excluded):
                continue
            if configured and name not in configured:
                continue
            if name:
                result.append(name)
        preferred = {"gemini-flash-latest": 0, "gemini-2.5-flash": 1}
        return sorted(result, key=lambda name: (preferred.get(name, 2), name))

    def generate(self, model: str, prompt: str, images: Sequence[tuple[str, bytes]] = ()) -> str:
        parts: list[dict] = [{"text": prompt}]
        parts.extend({"inlineData": {"mimeType": mime_type, "data": base64.b64encode(data).decode("ascii")}}
                     for mime_type, data in images)
        url = f"{self.base_url}/models/{quote(model.removeprefix('models/'), safe='')}:generateContent"
        image_manifest = [{"mime_type": mime_type, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                          for mime_type, data in images]
        log_event(logger, "provider_request", provider=self.name, method="POST", endpoint=url, model=model,
                  text_payload={"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 600}},
                  image_parts=image_manifest, binary_image_bytes_logged=False)
        try:
            response = requests.post(
                url,
                headers={**self._headers(), "Content-Type": "application/json"},
                json={"contents": [{"role": "user", "parts": parts}],
                      "generationConfig": {"temperature": 0.2, "maxOutputTokens": 600}},
                timeout=120,
            )
            log_event(logger, "provider_response", provider=self.name, operation="generate", model=model,
                      status=response.status_code, body=response.text[:100000])
            response.raise_for_status()
        except Exception as error:
            log_exception(logger, "provider_generation_failed", error)
            raise
        candidates = response.json().get("candidates", [])
        text = "\n".join(part.get("text", "") for part in candidates[0].get("content", {}).get("parts", [])
                          if isinstance(part.get("text"), str)) if candidates else ""
        if not text.strip():
            raise ValueError("Gemini returned no text content.")
        return text.strip()


class OpenAICompatibleCaptionProvider:
    """Adapter for LM Studio and other OpenAI chat-completions providers."""

    def __init__(self, base_url: str, api_key: str, models: list[str]):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        self.configured_models = models
        self.name = "LM Studio" if "127.0.0.1:1234" in self.base_url or "localhost:1234" in self.base_url else "OpenAI-compatible provider"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def list_models(self) -> list[str]:
        if not self.configured_models and self.base_url == "http://127.0.0.1:1234/v1":
            url = "http://127.0.0.1:1234/api/v0/models"
            log_event(logger, "provider_request", provider=self.name, method="GET", endpoint=url, operation="list_models")
            try:
                response = requests.get(url, timeout=4)
                log_event(logger, "provider_response", provider=self.name, operation="list_models",
                          status=response.status_code, body=response.text[:100000])
                response.raise_for_status()
            except Exception as error:
                log_exception(logger, "provider_list_models_failed", error)
                raise
            return [item["id"] for item in response.json().get("data", []) if item.get("type") == "vlm"]
        url = self.base_url + "/models"
        log_event(logger, "provider_request", provider=self.name, method="GET", endpoint=url, operation="list_models")
        try:
            response = requests.get(url, headers=self._headers(), timeout=6)
            log_event(logger, "provider_response", provider=self.name, operation="list_models",
                      status=response.status_code, body=response.text[:100000])
            response.raise_for_status()
        except Exception as error:
            log_exception(logger, "provider_list_models_failed", error)
            raise
        available = {item["id"] for item in response.json().get("data", [])}
        return [model for model in self.configured_models if model in available]

    def generate(self, model: str, prompt: str, images: Sequence[tuple[str, bytes]] = ()) -> str:
        content: list[dict] = [{"type": "text", "text": prompt}]
        content.extend({"type": "image_url", "image_url": {
            "url": f"data:{mime_type};base64,{base64.b64encode(data).decode('ascii')}"}}
                       for mime_type, data in images)
        url = self.base_url + "/chat/completions"
        image_manifest = [{"mime_type": mime_type, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                          for mime_type, data in images]
        log_event(logger, "provider_request", provider=self.name, method="POST", endpoint=url, model=model,
                  payload={"model": model, "prompt": prompt, "image_parts": image_manifest,
                           "temperature": 0.2, "max_tokens": 600})
        try:
            response = requests.post(url, headers=self._headers(), json={
            "model": model, "messages": [{"role": "user", "content": content}],
            "temperature": 0.2, "max_tokens": 600,
            }, timeout=120)
            log_event(logger, "provider_response", provider=self.name, operation="generate", model=model,
                      status=response.status_code, body=response.text[:100000])
            response.raise_for_status()
        except Exception as error:
            log_exception(logger, "provider_generation_failed", error)
            raise
        text = response.json()["choices"][0]["message"]["content"]
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Caption provider returned no text content.")
        return text.strip()


def create_caption_provider(provider_override: str | None = None) -> CaptionProvider:
    """Build the configured adapter; credentials remain in the local env file."""
    provider = (provider_override or os.getenv("CAPTION_PROVIDER", "gemini")).strip().lower()
    if provider == "gemini":
        return GeminiCaptionProvider(
            os.getenv("GEMINI_API_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"),
            os.getenv("GEMINI_API_KEY", ""),
        )
    if provider == "lm-studio":
        return OpenAICompatibleCaptionProvider(
            os.getenv("LM_STUDIO_BASE_URL", "http://127.0.0.1:1234/v1"),
            os.getenv("LM_STUDIO_API_KEY", ""),
            [model.strip() for model in os.getenv("LM_STUDIO_VISION_MODELS", "").split(",") if model.strip()],
        )
    if provider == "openai-compatible":
        return OpenAICompatibleCaptionProvider(
            os.getenv("CAPTION_BASE_URL", ""),
            os.getenv("CAPTION_API_KEY", ""),
            [model.strip() for model in os.getenv("CAPTION_VISION_MODELS", "").split(",") if model.strip()],
        )
    raise ValueError("CAPTION_PROVIDER must be gemini, lm-studio, or openai-compatible.")
