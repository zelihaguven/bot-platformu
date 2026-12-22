"""Dikte ve sesli konuşma uçları. Ses kaydı ve okunan metin saklanmaz, günlüğe yazılmaz."""

import logging
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from bot.model import ModelUnavailable
from bot.voice import Voice

_RECORDING_LIMIT = 5 * 1024 * 1024
_SPOKEN_LIMIT = 2000
_FORMATS = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/wav": "wav"}
_log = logging.getLogger(__name__)


def voice_routes(voice: Voice) -> APIRouter:
    routes = APIRouter()

    @routes.post("/transcribe")
    async def transcribe(request: Request) -> dict[str, str]:
        kind = request.headers.get("content-type", "").split(";")[0]
        if kind not in _FORMATS:
            raise HTTPException(415)
        audio = await _recording(request)
        try:
            text = await run_in_threadpool(voice.transcribe, audio, _FORMATS[kind])
        except ModelUnavailable as error:
            _log.warning("Ses yazıya çevrilemedi: %s", error)
            raise HTTPException(503) from error
        return {"text": text}

    @routes.post("/speak")
    def speak(text: Annotated[str, Form(min_length=1, max_length=_SPOKEN_LIMIT)]) -> Response:
        try:
            return Response(voice.speak(text), media_type="audio/mpeg")
        except ModelUnavailable as error:
            _log.warning("Cevap okunamadı: %s", error)
            raise HTTPException(503) from error

    return routes


async def _recording(request: Request) -> bytes:
    """Kayıt form olarak gelmez: form ayrıştırıcısı büyük dosyayı diske yazardı."""
    audio = bytearray()
    async for part in request.stream():
        audio += part
        if len(audio) > _RECORDING_LIMIT:
            raise HTTPException(413)
    return bytes(audio)
