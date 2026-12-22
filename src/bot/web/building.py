"""Bot kurma formu ve belge yükleme sayfası."""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Literal

import psycopg
from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from bot.building import (
    ICONS,
    BotText,
    GlossaryTerm,
    addable_documents,
    attach_document,
    bot_documents,
    create_bot,
    detach_document,
    parse_glossary,
    read_bot,
    save_bot,
)
from bot.embedding import Embed
from bot.ingest import add_document
from bot.model import ModelUnavailable
from bot.reading import PageReader
from bot.web.sidebar import read_sidebar, set_pinned

_NAME_BYTES = 200
_NAME_LIMIT = 80
_TEXT_LIMIT = 20_000

Person = Annotated[int, Form()]
Name = Annotated[str, Form(max_length=_NAME_LIMIT)]
Text = Annotated[str, Form(max_length=_TEXT_LIMIT)]


@dataclass(frozen=True)
class BuildingPages:
    connect: Callable[[], AbstractContextManager[psycopg.Connection]]
    embed: Embed
    reader: PageReader
    templates: Jinja2Templates

    def routes(self) -> APIRouter:
        routes = APIRouter(prefix="/bots")
        routes.get("/new")(self.new)
        routes.post("")(self.create)
        routes.get("/{bot_id}")(self.edit)
        routes.post("/{bot_id}")(self.save)
        routes.post("/{bot_id}/pin")(self.pin)
        routes.post("/{bot_id}/upload")(self.upload)
        routes.post("/{bot_id}/attach")(self.attach)
        routes.post("/{bot_id}/detach")(self.detach)
        return routes

    def form(
        self,
        request: Request,
        db: psycopg.Connection,
        user: int,
        bot_id: int | None,
        fields: dict[str, str],
        errors: Sequence[str] = (),
    ) -> HTMLResponse:
        side = read_sidebar(db, user)
        context: dict[str, Any] = {
            "side": side,
            "bot": next((bot for bot in side.bots if bot.id == bot_id), None),
            "fields": fields,
            "errors": errors,
            "icons": ICONS,
            "name_limit": _NAME_LIMIT,
            "text_limit": _TEXT_LIMIT,
        }
        if bot_id is not None:
            context["documents"] = bot_documents(db, user, bot_id)
            context["addable"] = addable_documents(db, user, bot_id)
        return self.templates.TemplateResponse(
            request, "bot_form.html", context, status_code=422 if errors else 200
        )

    def new(self, request: Request, user: int) -> HTMLResponse:
        with self.connect() as db:
            return self.form(request, db, user, None, _fields("", "", "", _next_icon(db, user)))

    def create(
        self,
        request: Request,
        user: Person,
        name: Name,
        instructions: Text,
        icon: Name,
        glossary: Text = "",
    ) -> Response:
        with self.connect() as db:
            try:
                text = BotText(name, instructions, parse_glossary(glossary), icon)
            except ValueError as error:
                fields = _fields(name, instructions, glossary, icon)
                return self.form(request, db, user, None, fields, [str(error)])
            bot_id = create_bot(db, user, text)
        return _to_bot(user, bot_id)

    def edit(self, request: Request, bot_id: int, user: int) -> HTMLResponse:
        with self.connect() as db:
            return self.form(request, db, user, bot_id, _saved(read_bot(db, user, bot_id)))

    def save(
        self,
        request: Request,
        bot_id: int,
        user: Person,
        name: Name,
        instructions: Text,
        icon: Name,
        glossary: Text = "",
    ) -> Response:
        with self.connect() as db:
            read_bot(db, user, bot_id)
            try:
                text = BotText(name, instructions, parse_glossary(glossary), icon)
            except ValueError as error:
                fields = _fields(name, instructions, glossary, icon)
                return self.form(request, db, user, bot_id, fields, [str(error)])
            save_bot(db, user, bot_id, text)
        return _to_bot(user, bot_id)

    def upload(
        self,
        request: Request,
        bot_id: int,
        user: Person,
        files: Annotated[list[UploadFile], File()],
        visibility: Annotated[Literal["private", "department", "company"], Form()],
    ) -> Response:
        errors = []
        with self.connect() as db:
            text = read_bot(db, user, bot_id)
            person = read_sidebar(db, user).user
            department = person.department if person and visibility == "department" else None
            if visibility == "department" and not department:
                message = "Departmanın yazılı değil, belge departmana açılamaz."
                return self.form(request, db, user, bot_id, _saved(text), [message])
            for file in files:
                try:
                    with TemporaryDirectory() as folder:
                        add_document(
                            db,
                            _store(file, Path(folder)),
                            user,
                            self.reader,
                            self.embed,
                            bot_id=bot_id,
                            visibility=visibility,
                            department=department,
                        )
                except (ValueError, ModelUnavailable) as error:
                    errors.append(f"Yüklenmedi. {error}")
            if errors:
                return self.form(request, db, user, bot_id, _saved(text), errors)
        return _to_bot(user, bot_id)

    def pin(self, bot_id: int, user: Person, pinned: Annotated[bool, Form()]) -> Response:
        with self.connect() as db:
            set_pinned(db, user, bot_id, pinned)
        return Response(status_code=204)

    def attach(self, bot_id: int, user: Person, document: Annotated[int, Form()]) -> Response:
        with self.connect() as db:
            attach_document(db, user, bot_id, document)
        return _to_bot(user, bot_id)

    def detach(self, bot_id: int, user: Person, document: Annotated[int, Form()]) -> Response:
        with self.connect() as db:
            detach_document(db, user, bot_id, document)
        return _to_bot(user, bot_id)


def _store(file: UploadFile, folder: Path) -> Path:
    """Belgenin adı dosya adından gelir; tarayıcının yolladığı klasör yolu atılır."""
    name = PureWindowsPath(file.filename or "").name
    if not name or "\0" in name or len(name.encode()) > _NAME_BYTES:
        raise ValueError(f"Dosya adı boş ya da çok uzun: {name[:60]}")
    path = folder / name
    path.write_bytes(file.file.read())
    return path


def _next_icon(db: psycopg.Connection, user: int) -> str:
    """Seçmeden kurulan botlar da birbirinden ayrılsın diye sıradaki şekil önerilir."""
    return list(ICONS)[len(read_sidebar(db, user).bots) % len(ICONS)]


def _saved(text: BotText) -> dict[str, str]:
    return _fields(text.name, text.instructions, _as_lines(text.glossary), text.icon)


def _fields(name: str, instructions: str, glossary: str, icon: str) -> dict[str, str]:
    return {"name": name, "instructions": instructions, "glossary": glossary, "icon": icon}


def _as_lines(glossary: Sequence[GlossaryTerm]) -> str:
    return "\n".join(f"{term} = {equivalent}" for term, equivalent in glossary)


def _to_bot(user: int, bot_id: int) -> RedirectResponse:
    """Sayfa yenilenince form yeniden gönderilmesin diye yönlendirilir."""
    return RedirectResponse(f"/bots/{bot_id}?user={user}", status_code=303)
