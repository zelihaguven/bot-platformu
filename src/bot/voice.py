"""Sesi yazıya, yazıyı sese çeviren servis. Ses yalnız bellekte tutulur, diske yazılmaz."""

import base64
from typing import Literal, Protocol

from bot.model import ModelUnavailable, OpenRouterClient, read_json

_LISTENING_MODEL = "elevenlabs/scribe-v2"
_SPEAKING_MODEL = "elevenlabs/eleven-flash-v2.5"
_SPEAKER = "sarah"
_LISTENING_SECONDS = 30.0
_SPEAKING_SECONDS = 20.0

type Language = Literal["tr", "en"]


class Voice(Protocol):
    def transcribe(self, audio: bytes, audio_format: str, language: Language) -> str: ...

    def speak(self, text: str) -> bytes:
        """MP3 döndürür."""
        ...


class OpenRouterVoice:
    def __init__(self, client: OpenRouterClient) -> None:
        self._client = client

    def transcribe(self, audio: bytes, audio_format: str, language: Language) -> str:
        body = {
            "language": language,
            "input_audio": {"data": base64.b64encode(audio).decode(), "format": audio_format},
        }
        reply = read_json(
            self._client.post("/audio/transcriptions", _LISTENING_MODEL, _LISTENING_SECONDS, body)
        )
        text = reply.get("text")
        if not isinstance(text, str):
            raise ModelUnavailable("Ses servisi metin döndürmedi")
        return text.strip()

    def speak(self, text: str) -> bytes:
        body = {"input": text, "voice": _SPEAKER, "response_format": "mp3"}
        reply = self._client.post("/audio/speech", _SPEAKING_MODEL, _SPEAKING_SECONDS, body)
        if not reply.headers.get("content-type", "").startswith("audio/"):
            raise ModelUnavailable("Ses servisi ses döndürmedi")
        return reply.content
