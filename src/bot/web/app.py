"""Ekranın uygulaması: React sayfası (frontend/) ve verisini veren uçlar (`api.py`)."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from bot.building import ICONS
from bot.embedding import Embed
from bot.ingest import readable_kinds
from bot.marketplace import DESCRIPTION_LIMIT
from bot.model import Model
from bot.photo import PhotoModel
from bot.voice import Voice
from bot.web.api import (
    NAME_LIMIT,
    QUESTION_LIMIT,
    REASON_LIMIT,
    TEXT_LIMIT,
    Options,
    api_routes,
)
from bot.web.document import read_page_image
from bot.web.photo import photo_routes
from bot.web.places import Connect
from bot.web.voice import voice_routes

HOST = "127.0.0.1"
_FOLDER = Path(__file__).parent
_BUILT = _FOLDER / "built"
"""frontend/ klasörünün derlenmiş hali."""


def create_app(
    connect: Connect,
    embed: Embed,
    model: Model,
    voice: Voice | None,
    photos: PhotoModel | None = None,
    *,
    test_model: bool,
) -> FastAPI:
    app = FastAPI(openapi_url=None)
    # Başka bir sitenin kendi alan adını bu bilgisayara yönlendirip ekranı okumasını engeller.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
    app.mount("/static", StaticFiles(directory=_FOLDER / "static"), name="static")
    app.mount("/assets", StaticFiles(directory=_BUILT / "assets"), name="assets")
    options = Options(
        icons=ICONS,
        question_limit=QUESTION_LIMIT,
        name_limit=NAME_LIMIT,
        text_limit=TEXT_LIMIT,
        description_limit=DESCRIPTION_LIMIT,
        reason_limit=REASON_LIMIT,
        upload_kinds=readable_kinds(),
        has_voice=voice is not None,
        has_photos=photos is not None,
        test_model=test_model,
    )
    app.include_router(api_routes(connect, embed, model, options))
    app.include_router(photo_routes(photos))
    if voice:
        app.include_router(voice_routes(voice))

    _guard(app)

    # Ekranların adreslerini React ayırır (frontend/src/address.ts); hepsi aynı sayfadır.
    @app.get("/")
    @app.get("/bots/{rest:path}")
    @app.get("/marketplace")
    @app.get("/marketplace/{rest:path}")
    def page() -> FileResponse:
        # Dosya adları içeriğe göre değişir; hangisinin geçerli olduğunu bu sayfa söyler.
        return FileResponse(_BUILT / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/page-image")
    def page_image(user: int, bot: int, chunk: int) -> Response:
        # Adreste yalnız numaralar durur; soru ve alıntı yoktur. Resim tarayıcıda saklanmaz.
        with connect() as db:
            image = read_page_image(db, user, bot, chunk)
        return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})

    return app


def _guard(app: FastAPI) -> None:
    @app.middleware("http")
    async def refuse_other_sites(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Giriş olmadığı için, açık duran başka bir site bu ekrana gizlice form gönderebilir ya
        # da sayfa resmini kendi sayfasına koyabilirdi.
        site = request.headers.get("sec-fetch-site", "same-origin")
        guarded = request.method != "GET" or request.url.path == "/page-image"
        if guarded and site != "same-origin":
            return Response(status_code=403)
        return await call_next(request)

    @app.exception_handler(PermissionError)
    def refuse(request: Request, error: PermissionError) -> Response:
        return JSONResponse({"detail": f"{error}.", "code": "not_allowed"}, status_code=403)
