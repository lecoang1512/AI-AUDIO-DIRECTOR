"""Minimal OpenAI-compatible HTTP client (chat completions + audio transcriptions).

Uses only the Python standard library (``urllib``) so no vendor SDK is needed
and the user can point the app at OpenAI, Azure-compatible gateways, OpenRouter,
Groq, a local Ollama / vLLM / LM Studio server, etc.  API keys are read from
environment variables or the local config file - never hard-coded.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Optional

from app.core.config import ProviderSettings


class AIProviderError(RuntimeError):
    pass


def parse_json_loose(text: str) -> dict:
    """Extract a JSON object from model output (handles ```json fences and chatter)."""
    if text is None:
        raise AIProviderError("Empty response from AI provider")
    raw = str(text).strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(raw[start:end + 1])
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
    raise AIProviderError("AI provider did not return valid JSON")


def image_data_uri(jpeg_bytes: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes).decode("ascii")


def _extract_message_content(payload: dict) -> str:
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIProviderError(f"Unexpected chat response shape: {str(payload)[:200]}") from exc
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return str(content or "")


class OpenAICompatibleClient:
    """Thin client for ``/chat/completions`` and ``/audio/transcriptions``."""

    def __init__(self, settings: ProviderSettings):
        if not settings.is_available():
            raise AIProviderError(f"Provider '{settings.provider}' is not configured")
        self.settings = settings
        self.base_url = settings.base_url.rstrip("/")
        self.timeout = float(settings.timeout or 90.0)

    # ------------------------------------------------------------ transport
    def _headers(self, content_type: str = "application/json") -> dict[str, str]:
        headers = {"Content-Type": content_type, "Accept": "application/json", "User-Agent": "AI-Audio-Director/0.1"}
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"
        return headers

    def _request(self, path: str, body: bytes, content_type: str = "application/json") -> dict:
        url = self.base_url + path
        last_error: Optional[Exception] = None
        for attempt in range(3):
            request = urllib.request.Request(url, data=body, headers=self._headers(content_type), method="POST")
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8", "replace")
                try:
                    return json.loads(raw or "{}")
                except ValueError as exc:
                    raise AIProviderError(f"Provider returned invalid JSON from {path}") from exc
            except urllib.error.HTTPError as exc:
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", "replace")[:600]
                except Exception:
                    pass
                last_error = AIProviderError(f"HTTP {exc.code} from AI provider: {detail or exc.reason}")
                if exc.code in (408, 409, 425, 429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise last_error from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = AIProviderError(f"Could not reach AI provider at {self.base_url}: {exc}")
                if attempt < 2:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise last_error from exc
        raise last_error or AIProviderError("Unknown AI provider error")

    # ---------------------------------------------------------------- chat
    def chat_json(self, messages: list[dict], max_tokens: int = 1500, temperature: float = 0.2) -> dict:
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        body = json.dumps({**payload, "response_format": {"type": "json_object"}}).encode("utf-8")
        try:
            response = self._request("/chat/completions", body)
        except AIProviderError as exc:
            message = str(exc).lower()
            if "response_format" in message or "http 400" in message or "http 422" in message:
                # Some OpenAI-compatible servers do not support response_format.
                response = self._request("/chat/completions", json.dumps(payload).encode("utf-8"))
            else:
                raise
        return parse_json_loose(_extract_message_content(response))

    def chat_text(self, messages: list[dict], max_tokens: int = 1000, temperature: float = 0.2) -> str:
        payload = {"model": self.settings.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        response = self._request("/chat/completions", json.dumps(payload).encode("utf-8"))
        return _extract_message_content(response)

    # ------------------------------------------------------- transcription
    def transcribe(self, audio_path: Path | str, model: Optional[str] = None) -> dict:
        audio_path = Path(audio_path)
        if not audio_path.is_file():
            raise AIProviderError(f"Audio file for transcription not found: {audio_path}")
        boundary = "----AADBoundary" + uuid.uuid4().hex
        parts: list[bytes] = []

        def field(name: str, value: str) -> None:
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8")
            )

        field("model", model or self.settings.model or "whisper-1")
        field("response_format", "verbose_json")
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{audio_path.name}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
        )
        parts.append(audio_path.read_bytes())
        parts.append(b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(parts)
        return self._request("/audio/transcriptions", body, content_type=f"multipart/form-data; boundary={boundary}")
