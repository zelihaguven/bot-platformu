"""Fotoğraftaki yazıyı soru kutusuna getiren uç. Fotoğraf ve okunan yazı saklanmaz, günlüğe
yazılmaz."""

import logging

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from bot.model import ModelUnavailable
from bot.photo import PhotoModel, photo_text
from bot.web.body import read_body

_PHOTO_LIMIT = 4 * 1024 * 1024
_JPEG_START = b"\xff\xd8\xff"
_log = logging.getLogger(__name__)


def photo_routes(model: PhotoModel | None) -> APIRouter:
    """Model yoksa boş döner; ekrandaki düğme de kapalıdır."""
    routes = APIRouter()
    if model is None:
        return routes

    @routes.post("/read-photo")
    async def read_photo(request: Request) -> dict[str, str]:
        photo = await read_body(request, _PHOTO_LIMIT)
        # Tarayıcı her fotoğrafı küçültüp JPEG yapar; konum bilgisi de o sırada düşer.
        if not photo.startswith(_JPEG_START):
            raise HTTPException(415)
        try:
            return {"text": await run_in_threadpool(photo_text, model, photo)}
        except ModelUnavailable as error:
            _log.warning("Fotoğraf okunamadı: %s", error)
            raise HTTPException(503) from error

    return routes
