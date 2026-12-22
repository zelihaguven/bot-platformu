"""Soru sorma ekranı. Bot, belge izni ve cevap kuralları burada yinelenmez; veritabanındaki
fonksiyonlar ve `answer` çağrılır. Soru ve cevap hiçbir yere kaydedilmez."""

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import psycopg
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from psycopg.rows import class_row
from starlette.middleware.trustedhost import TrustedHostMiddleware

from bot.answering import Answer, Clarification, answer
from bot.embedding import Embed
from bot.model import Model, ModelUnavailable

HOST = "127.0.0.1"
_FOLDER = Path(__file__).parent
_QUESTION_LIMIT = 2000
_log = logging.getLogger(__name__)

Connect = Callable[[], AbstractContextManager[psycopg.Connection]]
Question = Annotated[str, Form(min_length=1, max_length=_QUESTION_LIMIT)]
Earlier = Annotated[str, Form(max_length=_QUESTION_LIMIT)]


@dataclass(frozen=True)
class User:
    id: int
    name: str
    department: str | None


@dataclass(frozen=True)
class Bot:
    id: int
    name: str
    has_documents: bool
    documents: list[str]
    """Seçili kişinin görebildiği belgeler; göremedikleri sayılmaz ve adları yazılmaz."""


@dataclass(frozen=True)
class CitedPlace:
    title: str
    place: str
    quotes: list[str]


def create_app(connect: Connect, embed: Embed, model: Model, *, test_model: bool) -> FastAPI:
    app = FastAPI(openapi_url=None)
    # Başka bir sitenin kendi alan adını bu bilgisayara yönlendirip ekranı okumasını engeller.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])
    app.mount("/static", StaticFiles(directory=_FOLDER / "static"), name="static")
    templates = Jinja2Templates(directory=_FOLDER / "templates")

    @app.get("/")
    def page(request: Request, user: int | None = None, bot: int | None = None) -> HTMLResponse:
        with connect() as db:
            users = _users(db)
            chosen_user = next((u for u in users if u.id == user), users[0] if users else None)
            bots = _bots(db, chosen_user.id) if chosen_user else []
        chosen_bot = next((b for b in bots if b.id == bot), bots[0] if bots else None)
        return templates.TemplateResponse(
            request,
            "page.html",
            {
                "users": users,
                "user": chosen_user,
                "bots": bots,
                "bot": chosen_bot,
                "test_model": test_model,
                "question_limit": _QUESTION_LIMIT,
            },
        )

    @app.post("/ask")
    def ask(
        request: Request,
        user: Annotated[int, Form()],
        bot: Annotated[int, Form()],
        question: Question,
        first_question: Earlier = "",
        asked: Earlier = "",
    ) -> HTMLResponse:
        clarification = Clarification(first_question, asked) if first_question and asked else None
        try:
            with connect() as db:
                reply = answer(db, user, bot, question, embed, model, clarification)
        except PermissionError as error:
            return templates.TemplateResponse(
                request, "error.html", {"message": f"{error}."}, status_code=403
            )
        except ModelUnavailable as error:
            _log.warning("Model cevap vermedi: %s", error)
            message = "Şu an cevap veremiyorum. Biraz sonra yeniden dene."
            return templates.TemplateResponse(
                request, "error.html", {"message": message}, status_code=503
            )
        return templates.TemplateResponse(
            request,
            "answer.html",
            {
                "reply": reply,
                "places": cited_places(reply),
                "question": question,
                "question_limit": _QUESTION_LIMIT,
            },
        )

    return app


def cited_places(reply: Answer) -> list[CitedPlace]:
    """Cevabın dayandığı yerler; aynı yer bir kez, bütün alıntılarıyla geçer."""
    quotes: dict[tuple[str, str], list[str]] = {}
    for sentence in reply.sentences:
        found = quotes.setdefault((sentence.source.title, sentence.source.place), [])
        if sentence.quote not in found:
            found.append(sentence.quote)
    return [CitedPlace(title, place, found) for (title, place), found in quotes.items()]


def _users(db: psycopg.Connection) -> list[User]:
    with db.cursor(row_factory=class_row(User)) as cursor:
        return cursor.execute("SELECT id, name, department FROM users ORDER BY id").fetchall()


def _bots(db: psycopg.Connection, user_id: int) -> list[Bot]:
    with db.cursor(row_factory=class_row(Bot)) as cursor:
        return cursor.execute(
            "SELECT id, name, "
            "EXISTS (SELECT FROM bot_documents WHERE bot_id = bots.id) AS has_documents, "
            "ARRAY(SELECT title FROM documents "
            "WHERE id IN (SELECT searchable_documents(%(user)s, bots.id)) ORDER BY title) "
            "AS documents "
            "FROM bots WHERE id IN (SELECT usable_bots(%(user)s)) ORDER BY name, id",
            {"user": user_id},
        ).fetchall()
