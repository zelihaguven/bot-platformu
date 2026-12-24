"""Ekranın uygulaması ve soru sorma sayfası. Bot, belge izni ve cevap kuralları burada
yinelenmez; veritabanındaki fonksiyonlar ve `answer` çağrılır. Soru ve cevap kaydedilmez."""

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from bot.answering import Earlier, Unanswered, answer
from bot.building import ICONS
from bot.embedding import Embed
from bot.ingest import readable_kinds
from bot.marketplace import DESCRIPTION_LIMIT
from bot.model import Model
from bot.photo import PhotoModel
from bot.reading import PageReader
from bot.routing import bots_for
from bot.sharing import mark_opened
from bot.spoken import speech
from bot.voice import Voice
from bot.web.api import QUESTION_LIMIT, Options, api_routes
from bot.web.building import NAME_LIMIT, TEXT_LIMIT, BuildingPages
from bot.web.document import read_page_image, read_part
from bot.web.marketplace import REASON_LIMIT, MarketplacePages
from bot.web.photo import photo_routes
from bot.web.places import Connect, cited_places, unanswered_message
from bot.web.sidebar import read_sidebar
from bot.web.voice import voice_routes

HOST = "127.0.0.1"
_FOLDER = Path(__file__).parent
MARKET = {"name": "Marketplace", "to": "Marketplace'e"}
"""Ekranda görünen ad ve "nereye" hali; ad değişirse yalnız burası değişir."""
_log = logging.getLogger(__name__)

Question = Annotated[str, Form(min_length=1, max_length=QUESTION_LIMIT)]
EarlierText = Annotated[str, Form(max_length=QUESTION_LIMIT)]


def create_app(
    connect: Connect,
    embed: Embed,
    model: Model,
    reader: PageReader,
    voice: Voice | None,
    photos: PhotoModel | None = None,
    *,
    test_model: bool,
) -> FastAPI:
    app = FastAPI(openapi_url=None)
    # Başka bir sitenin kendi alan adını bu bilgisayara yönlendirip ekranı okumasını engeller.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
    app.mount("/static", StaticFiles(directory=_FOLDER / "static"), name="static")
    templates = Jinja2Templates(directory=_FOLDER / "templates")
    templates.env.globals["test_model"] = test_model
    templates.env.globals["market"] = MARKET
    templates.env.globals["has_voice"] = voice is not None
    templates.env.globals["has_photos"] = photos is not None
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
    app.include_router(find_bot_routes(connect, embed))
    app.include_router(photo_routes(photos))
    if voice:
        app.include_router(voice_routes(voice))
    app.include_router(BuildingPages(connect, embed, reader, templates).routes())
    app.include_router(MarketplacePages(connect, templates).routes())

    _guard(app, templates)

    @app.get("/")
    def page(request: Request, user: int | None = None, bot: int | None = None) -> HTMLResponse:
        with connect() as db:
            mark_opened(db, user, bot)
            side = read_sidebar(db, user)
        chosen = next((item for item in side.bots if item.id == bot), None)
        return templates.TemplateResponse(
            request,
            "talk.html" if chosen else "home.html",
            {"side": side, "bot": chosen, "question_limit": QUESTION_LIMIT},
        )

    @app.post("/ask")
    def ask(
        request: Request,
        user: Annotated[int, Form()],
        bot: Annotated[int, Form()],
        question: Question,
        earlier_question: EarlierText = "",
        earlier_reply: EarlierText = "",
        clarifying: Annotated[bool, Form()] = False,
    ) -> HTMLResponse:
        earlier = (
            Earlier(earlier_question, earlier_reply, clarifying)
            if earlier_question and earlier_reply
            else None
        )
        try:
            with connect() as db:
                reply = answer(db, user, bot, question, embed, model, earlier)
        except Unanswered as error:
            _log.warning("Model cevap vermedi: %s", error)
            return templates.TemplateResponse(
                request,
                "error.html",
                {"message": unanswered_message(error), "places": cited_places(error.look_at)},
                status_code=503,
            )
        return templates.TemplateResponse(
            request,
            "answer.html",
            {
                "reply": reply,
                "places": cited_places([(s.source, s.quote) for s in reply.sentences]),
                "speech": speech(reply),
                "question_limit": QUESTION_LIMIT,
            },
        )

    @app.post("/source")
    def source(
        request: Request,
        user: Annotated[int, Form()],
        bot: Annotated[int, Form()],
        chunk: Annotated[int, Form()],
        quote: Annotated[list[str], Form()] = [],  # noqa: B006
        cited: Annotated[int | None, Form()] = None,
    ) -> HTMLResponse:
        # Alıntı adreste durup sunucu günlüğüne düşmesin diye POST.
        with connect() as db:
            part = read_part(db, user, bot, chunk, quote, cited)
        return templates.TemplateResponse(
            request, "document.html", {"part": part, "user": user, "bot": bot}
        )

    @app.get("/page-image")
    def page_image(user: int, bot: int, chunk: int) -> Response:
        # Adreste yalnız numaralar durur; soru ve alıntı yoktur. Resim tarayıcıda saklanmaz.
        with connect() as db:
            image = read_page_image(db, user, bot, chunk)
        return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})

    return app


def _guard(app: FastAPI, templates: Jinja2Templates) -> None:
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
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": f"{error}.", "code": "not_allowed"}, status_code=403)
        return templates.TemplateResponse(
            request, "error.html", {"message": f"{error}."}, status_code=403
        )


def find_bot_routes(connect: Connect, embed: Embed) -> APIRouter:
    routes = APIRouter()

    @routes.post("/find-bot")
    def find_bot(
        user: Annotated[int, Form()], question: Question
    ) -> dict[Literal["bots"], list[int]]:
        """Ana ekrandaki sorunun gideceği bot; birden çoksa kişi seçer, boşsa bulunamadı."""
        with connect() as db:
            return {"bots": bots_for(db, user, question, embed)}

    return routes
