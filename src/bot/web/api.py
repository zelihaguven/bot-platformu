"""React ekranının JSON uçları. Biçimi docs/ekran-sunucu.md anlatır; kurallar burada değil,
çağrılan işlevlerdedir."""

import json
import logging
from collections.abc import Generator, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.types import Receive, Scope, Send

from bot.answering import Answer, Earlier, Unanswered, Written, write_answer
from bot.building import (
    BotDocument,
    BotText,
    OldInstructions,
    addable_documents,
    attach_documents,
    bot_documents,
    create_bot,
    detach_document,
    old_instructions,
    read_bot,
    save_bot,
)
from bot.embedding import Embed
from bot.marketplace import (
    DESCRIPTION_LIMIT,
    Listing,
    ListingDocument,
    approve_listing,
    bot_listings,
    listing_documents,
    listing_text,
    listings,
    read_listing,
    reject_listing,
    remove_listing,
    submit_listing,
    take_listing,
    waiting_listings,
)
from bot.model import Model
from bot.routing import bots_for
from bot.sharing import (
    Titled,
    close_document,
    delete_bot,
    delete_document,
    mark_opened,
    preview_share,
    share_bot,
    take_copy,
)
from bot.spoken import speech
from bot.uploads import (
    Upload,
    Visibility,
    bot_uploads,
    file_name,
    queue_upload,
    remove_upload,
)
from bot.web.document import Part, read_part
from bot.web.places import CitedPlace, Connect, cited_places, unanswered_message
from bot.web.sidebar import Sidebar, departments, read_sidebar, set_pinned

QUESTION_LIMIT = 2000
NAME_LIMIT = 80
TEXT_LIMIT = 20_000
REASON_LIMIT = 300
_log = logging.getLogger(__name__)

type Question = Annotated[str, Field(min_length=1, max_length=QUESTION_LIMIT)]
type EarlierText = Annotated[str, Field(min_length=1, max_length=QUESTION_LIMIT)]
type Name = Annotated[str, Field(max_length=NAME_LIMIT)]
type Description = Annotated[str, Field(max_length=DESCRIPTION_LIMIT)]


class QuestionIn(BaseModel):
    question: Question


class EarlierIn(BaseModel):
    question: EarlierText
    reply: EarlierText
    clarifying: bool = False


class AskIn(QuestionIn):
    bot: int
    earlier: EarlierIn | None = None


class SourceIn(BaseModel):
    bot: int
    chunk: int
    quotes: list[str] = []
    cited: int | None = None


class BotIn(BaseModel):
    name: Name
    instructions: Annotated[str, Field(max_length=TEXT_LIMIT)]
    icon: str
    description: Description = ""
    glossary: list[tuple[Name, Name]] = []

    def text(self) -> BotText:
        if not all(side.strip() for term in self.glossary for side in term):
            raise ValueError("Sözlükte terimin ve karşılığının ikisi de yazılmalı.")
        # Aynı satır iki kez yazıldıysa veritabanı reddeder.
        terms = list(dict.fromkeys((a.strip(), b.strip()) for a, b in self.glossary))
        return BotText(self.name, self.instructions, terms, self.icon, self.description)


class NewBotIn(BotIn):
    company: bool = False
    department: str | None = None


class PinIn(BaseModel):
    pinned: bool


class ShareIn(BaseModel):
    to: int
    documents: list[int] = []


class AttachIn(BaseModel):
    documents: list[int]


class SubmitIn(BaseModel):
    description: Description
    documents: list[int] = []


class RejectIn(BaseModel):
    reason: Annotated[str, Field(max_length=REASON_LIMIT)]


@dataclass(frozen=True)
class Options:
    """Ekranın bir kez öğreneceği, kişiye göre değişmeyen şeyler."""

    icons: dict[str, str]
    question_limit: int
    name_limit: int
    text_limit: int
    description_limit: int
    reason_limit: int
    upload_kinds: list[str]
    """Dosya seçme penceresinin göstereceği uzantılar."""
    has_voice: bool
    has_photos: bool
    test_model: bool


@dataclass(frozen=True)
class Home:
    side: Sidebar
    departments: list[str]
    options: Options


@dataclass(frozen=True)
class Created:
    id: int


@dataclass(frozen=True)
class BotForm:
    text: BotText
    old_instructions: list[OldInstructions]
    documents: list[BotDocument]
    addable: list[Titled]
    listings: list[Listing]


@dataclass(frozen=True)
class SharePreview:
    going: list[Titled]
    staying: list[Titled]
    opening: list[int]


@dataclass(frozen=True)
class Waiting:
    listing: Listing
    text: BotText
    documents: list[ListingDocument]


@contextmanager
def _told() -> Iterator[None]:
    """Kuralın kendi cümlesi ekrana gider; başka yerden gelen ValueError hata olarak kalır."""
    try:
        yield
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


def api_routes(connect: Connect, embed: Embed, model: Model, options: Options) -> APIRouter:
    routes = APIRouter(prefix="/api")

    @routes.get("/home")
    def home(user: int | None = None, bot: int | None = None) -> Home:
        with connect() as db:
            mark_opened(db, user, bot)
            side = read_sidebar(db, user)
        return Home(side, departments(side), options)

    @routes.post("/find-bot")
    def find_bot(user: int, body: QuestionIn) -> dict[str, list[int]]:
        with connect() as db:
            return {"bots": bots_for(db, user, body.question, embed)}

    @routes.post("/ask")
    def ask(user: int, body: AskIn) -> StreamingResponse:
        earlier = Earlier(**body.earlier.model_dump()) if body.earlier else None
        with connect() as db:
            _check_usable(db, user, body.bot)
        lines = _reply_lines(connect, embed, model, user, body, earlier)
        return _Lines(lines)

    @routes.post("/source")
    def source(user: int, body: SourceIn) -> Part:
        with connect() as db:
            return read_part(db, user, body.bot, body.chunk, body.quotes, body.cited)

    _bot_routes(routes, connect)
    _sharing_routes(routes, connect)
    _document_routes(routes, connect)
    _market_routes(routes, connect)
    return routes


class _Lines(StreamingResponse):
    """Soran durdurunca model ve veritabanı bağlantısı da hemen kapanır."""

    def __init__(self, lines: Generator[str]) -> None:
        super().__init__(lines, media_type="application/x-ndjson")
        self._lines = lines

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._lines.close()


def _reply_lines(
    connect: Connect,
    embed: Embed,
    model: Model,
    user: int,
    body: AskIn,
    earlier: Earlier | None,
) -> Generator[str]:
    """Akış başladıktan sonra durum kodu değişemez; hata da bir satır olarak gider."""
    try:
        with connect() as db:
            writing = write_answer(db, user, body.bot, body.question, embed, model, earlier)
            reply = yield from _text_lines(writing)
    except Unanswered as error:
        _log.warning("Model cevap vermedi: %s", error)
        code = "no_internet" if error.no_internet else "no_service"
        yield _error(unanswered_message(error), code, cited_places(error.look_at))
        return
    except Exception:
        _log.exception("Cevap yazılamadı")
        yield _error("Cevap alınamadı. Yeniden sormayı dene.", "failed")
        return
    cited = cited_places((s.source, s.quote) for s in reply.sentences)
    yield _line(
        {
            "type": "done",
            "answer": {
                "kind": reply.kind,
                "text": reply.text,
                "sentences": [
                    {
                        "text": s.text,
                        "unconfirmed": s.unconfirmed,
                        "from_picture": s.from_picture,
                    }
                    for s in reply.sentences
                ],
                "places": [asdict(place) for place in cited],
                "nearby": [asdict(place) for place in cited_places((s, "") for s in reply.nearby)],
                "documents": reply.documents,
                "understood": reply.understood,
                "question": reply.question,
                "absent_codes": reply.absent_codes,
                "documents_withheld": reply.documents_withheld,
                "speech": speech(reply),
            },
        }
    )


def _text_lines(writing: Written[Answer]) -> Generator[str, None, Answer]:
    while True:
        try:
            text = next(writing)
        except StopIteration as finished:
            reply: Answer = finished.value
            return reply
        yield _line({"type": "text", "text": text})


def _error(detail: str, code: str, places: Sequence[CitedPlace] = ()) -> str:
    shown = [asdict(place) for place in places]
    return _line({"type": "error", "detail": detail, "code": code, "places": shown})


def _line(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False) + "\n"


def _check_usable(db: psycopg.Connection, user: int, bot: int) -> None:
    if db.execute("SELECT WHERE %s IN (SELECT usable_bots(%s))", (bot, user)).rowcount == 0:
        raise PermissionError("Bu bot yok ya da sana açık değil")


def _bot_routes(routes: APIRouter, connect: Connect) -> None:
    @routes.post("/bots", status_code=201)
    def create(user: int, body: NewBotIn) -> Created:
        with connect() as db, _told():
            department = body.department if body.company else None
            if department and department not in departments(read_sidebar(db, user)):
                raise ValueError("Böyle bir departman yok.")
            bot = create_bot(
                db, user, body.text(), company=body.company, department=department or None
            )
        return Created(bot)

    @routes.get("/bots/{bot}")
    def form(bot: int, user: int) -> BotForm:
        with connect() as db:
            return BotForm(
                read_bot(db, user, bot),
                old_instructions(db, user, bot),
                bot_documents(db, user, bot),
                addable_documents(db, user, bot),
                bot_listings(db, user, bot),
            )

    @routes.put("/bots/{bot}", status_code=204)
    def save(bot: int, user: int, body: BotIn) -> None:
        with connect() as db, _told():
            save_bot(db, user, bot, body.text())

    @routes.delete("/bots/{bot}", status_code=204)
    def delete(bot: int, user: int) -> None:
        with connect() as db:
            delete_bot(db, user, bot)


def _sharing_routes(routes: APIRouter, connect: Connect) -> None:
    @routes.put("/bots/{bot}/pin", status_code=204)
    def pin(bot: int, user: int, body: PinIn) -> None:
        with connect() as db:
            set_pinned(db, user, bot, body.pinned)

    @routes.post("/bots/{bot}/copy", status_code=201)
    def copy(bot: int, user: int) -> Created:
        with connect() as db:
            return Created(take_copy(db, user, bot))

    @routes.get("/bots/{bot}/share")
    def preview(bot: int, user: int, to: int) -> SharePreview:
        with connect() as db, _told():
            found = preview_share(db, user, bot, to)
        return SharePreview(found.going, found.staying, sorted(found.opening))

    @routes.post("/bots/{bot}/share", status_code=204)
    def share(bot: int, user: int, body: ShareIn) -> None:
        with connect() as db, _told():
            share_bot(db, user, bot, body.to, body.documents)


def _document_routes(routes: APIRouter, connect: Connect) -> None:
    @routes.post("/bots/{bot}/uploads", status_code=202)
    def upload(
        bot: int,
        user: int,
        files: Annotated[list[UploadFile], File()],
        visibility: Annotated[Visibility, Form()] = "private",
    ) -> list[Upload]:
        with connect() as db, _told():
            for name, file in [(file_name(file.filename), file) for file in files]:
                queue_upload(db, user, bot, name, file.file.read(), visibility)
            return bot_uploads(db, user, bot)

    @routes.get("/bots/{bot}/uploads")
    def uploads(bot: int, user: int) -> list[Upload]:
        with connect() as db:
            return bot_uploads(db, user, bot)

    @routes.delete("/uploads/{upload}", status_code=204)
    def forget(upload: int, user: int) -> None:
        with connect() as db:
            remove_upload(db, user, upload)

    @routes.post("/bots/{bot}/documents", status_code=204)
    def attach(bot: int, user: int, body: AttachIn) -> None:
        with connect() as db:
            attach_documents(db, user, bot, body.documents)

    @routes.delete("/bots/{bot}/documents/{document}", status_code=204)
    def detach(bot: int, document: int, user: int) -> None:
        with connect() as db:
            detach_document(db, user, bot, document)

    @routes.post("/documents/{document}/close", status_code=204)
    def close(document: int, user: int) -> None:
        with connect() as db:
            close_document(db, user, document)

    @routes.delete("/documents/{document}", status_code=204)
    def delete(document: int, user: int) -> None:
        with connect() as db:
            delete_document(db, user, document)


def _market_routes(routes: APIRouter, connect: Connect) -> None:
    @routes.get("/marketplace")
    def browse(user: int) -> Sequence[Listing]:
        with connect() as db:
            return listings(db, user)

    @routes.get("/marketplace/waiting")
    def waiting(user: int) -> list[Waiting]:
        with connect() as db:
            return [
                Waiting(
                    listing,
                    listing_text(db, user, listing.id),
                    listing_documents(db, user, listing.id),
                )
                for listing in waiting_listings(db, user)
            ]

    @routes.get("/marketplace/{listing}")
    def one(listing: int, user: int) -> Listing:
        with connect() as db:
            return read_listing(db, user, listing)

    @routes.post("/bots/{bot}/submit", status_code=201)
    def submit(bot: int, user: int, body: SubmitIn) -> Created:
        with connect() as db, _told():
            return Created(submit_listing(db, user, bot, body.description, body.documents))

    @routes.post("/marketplace/{listing}/take", status_code=201)
    def take(listing: int, user: int) -> Created:
        with connect() as db:
            return Created(take_listing(db, user, listing))

    @routes.post("/marketplace/{listing}/approve", status_code=204)
    def approve(listing: int, user: int) -> None:
        with connect() as db, _told():
            approve_listing(db, user, listing)

    @routes.post("/marketplace/{listing}/reject", status_code=204)
    def reject(listing: int, user: int, body: RejectIn) -> None:
        with connect() as db, _told():
            reject_listing(db, user, listing, body.reason)

    @routes.delete("/marketplace/{listing}", status_code=204)
    def remove(listing: int, user: int) -> None:
        with connect() as db:
            remove_listing(db, user, listing)
