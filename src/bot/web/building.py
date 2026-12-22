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
    old_instructions,
    parse_glossary,
    read_bot,
    save_bot,
)
from bot.embedding import Embed
from bot.ingest import add_document
from bot.marketplace import DESCRIPTION_LIMIT, bot_listings
from bot.model import ModelUnavailable
from bot.reading import PageReader
from bot.sharing import (
    close_document,
    delete_bot,
    delete_document,
    mark_opened,
    preview_share,
    share_bot,
    take_copy,
)
from bot.web.sidebar import Bot, Sidebar, read_sidebar, set_pinned

_NAME_BYTES = 200
_NAME_LIMIT = 80
_TEXT_LIMIT = 20_000

Description = Annotated[str, Form(max_length=DESCRIPTION_LIMIT)]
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
        routes.post("/{bot_id}/close")(self.close)
        routes.post("/{bot_id}/delete-document")(self.delete_document)
        routes.post("/{bot_id}/delete")(self.delete)
        routes.post("/{bot_id}/copy")(self.copy)
        routes.get("/{bot_id}/share")(self.choose_recipient)
        routes.post("/{bot_id}/share")(self.share)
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
            "bot": _find(side.bots, bot_id),
            "departments": _departments(side),
            "fields": fields,
            "errors": errors,
            "icons": ICONS,
            "name_limit": _NAME_LIMIT,
            "text_limit": _TEXT_LIMIT,
            "description_limit": DESCRIPTION_LIMIT,
        }
        if bot_id is not None:
            context["upload_department"] = _upload_department(side, bot_id)
            context["listings"] = bot_listings(db, user, bot_id)
            context["old_instructions"] = old_instructions(db, user, bot_id)
            context["documents"] = bot_documents(db, user, bot_id)
            context["addable"] = addable_documents(db, user, bot_id)
        return self.templates.TemplateResponse(
            request, "bot_form.html", context, status_code=422 if errors else 200
        )

    def new(self, request: Request, user: int) -> HTMLResponse:
        with self.connect() as db:
            return self.form(request, db, user, None, _fields("", "", "", _next_icon(db, user), ""))

    def create(
        self,
        request: Request,
        user: Person,
        name: Name,
        instructions: Text,
        icon: Name,
        glossary: Text = "",
        description: Description = "",
        company: Annotated[bool, Form()] = False,
        department: Name = "",
    ) -> Response:
        with self.connect() as db:
            try:
                if (
                    company
                    and department
                    and department not in _departments(read_sidebar(db, user))
                ):
                    raise ValueError("Böyle bir departman yok.")
                text = BotText(name, instructions, parse_glossary(glossary), icon, description)
            except ValueError as error:
                fields = _fields(name, instructions, glossary, icon, description)
                fields |= {"company": "1" if company else "", "department": department}
                return self.form(request, db, user, None, fields, [str(error)])
            only = department if company and department else None
            bot_id = create_bot(db, user, text, company=company, department=only)
        return _to_bot(user, bot_id)

    def edit(
        self, request: Request, bot_id: int, user: int, old: int | None = None
    ) -> HTMLResponse:
        """`old` verilirse talimatın o eski hali kutuya gelir; kaydedilene kadar bot değişmez."""
        with self.connect() as db:
            mark_opened(db, user, bot_id)
            fields = _saved(read_bot(db, user, bot_id))
            for version in old_instructions(db, user, bot_id):
                if version.id == old:
                    fields["instructions"] = version.instructions
            return self.form(request, db, user, bot_id, fields)

    def save(
        self,
        request: Request,
        bot_id: int,
        user: Person,
        name: Name,
        instructions: Text,
        icon: Name,
        glossary: Text = "",
        description: Description = "",
    ) -> Response:
        with self.connect() as db:
            read_bot(db, user, bot_id)
            try:
                text = BotText(name, instructions, parse_glossary(glossary), icon, description)
            except ValueError as error:
                fields = _fields(name, instructions, glossary, icon, description)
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
            side = read_sidebar(db, user)
            department = _upload_department(side, bot_id) if visibility == "department" else None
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

    def close(self, bot_id: int, user: Person, document: Annotated[int, Form()]) -> Response:
        with self.connect() as db:
            close_document(db, user, document)
        return _to_bot(user, bot_id)

    def delete_document(
        self, bot_id: int, user: Person, document: Annotated[int, Form()]
    ) -> Response:
        with self.connect() as db:
            delete_document(db, user, document)
        return _to_bot(user, bot_id)

    def delete(self, bot_id: int, user: Person) -> Response:
        with self.connect() as db:
            delete_bot(db, user, bot_id)
        return RedirectResponse(f"/?user={user}", status_code=303)

    def copy(self, bot_id: int, user: Person) -> Response:
        with self.connect() as db:
            copy = take_copy(db, user, bot_id)
        return RedirectResponse(f"/bots/{copy}?user={user}&copied=1", status_code=303)

    def choose_recipient(
        self,
        request: Request,
        bot_id: int,
        user: int,
        to: int | None = None,
        shared: int | None = None,
    ) -> HTMLResponse:
        """`to` seçilince ne gideceği gösterilir; `shared`, az önce paylaşılan kişidir."""
        with self.connect() as db:
            side = read_sidebar(db, user)
            bot = _find(side.bots, bot_id)
            if bot is None or bot.company:
                raise PermissionError("Bir botu yalnız sahibi paylaşabilir")
            people = {person.id: person for person in side.users if person.id != user}
            preview = preview_share(db, user, bot_id, to) if to and to in people else None
            documents = {document.id: document for document in bot_documents(db, user, bot_id)}
        context = {
            "side": side,
            "bot": bot,
            "people": people.values(),
            "to": people.get(to) if to else None,
            "preview": preview,
            "documents": documents,
            "shared": people.get(shared) if shared else None,
        }
        return self.templates.TemplateResponse(request, "share.html", context)

    def share(
        self,
        bot_id: int,
        user: Person,
        to: Person,
        with_documents: Annotated[bool, Form()] = False,
        document: Annotated[list[int], Form()] = [],  # noqa: B006
    ) -> Response:
        with self.connect() as db:
            share_bot(db, user, bot_id, to, document if with_documents else ())
        return RedirectResponse(f"/bots/{bot_id}/share?user={user}&shared={to}", status_code=303)


def _find(bots: Sequence[Bot], bot_id: int | None) -> Bot | None:
    return next((bot for bot in bots if bot.id == bot_id), None)


def _departments(side: Sidebar) -> list[str]:
    return sorted({user.department for user in side.users if user.department})


def _upload_department(side: Sidebar, bot_id: int) -> str | None:
    """Departman botuna yüklenen belge o departmana açılır, yükleyen yöneticininkine değil."""
    bot = _find(side.bots, bot_id)
    return (bot and bot.department) or (side.user and side.user.department) or None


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
    return _fields(
        text.name, text.instructions, _as_lines(text.glossary), text.icon, text.description
    )


def _fields(
    name: str, instructions: str, glossary: str, icon: str, description: str
) -> dict[str, str]:
    return {
        "name": name,
        "instructions": instructions,
        "glossary": glossary,
        "icon": icon,
        "description": description,
    }


def _as_lines(glossary: Sequence[GlossaryTerm]) -> str:
    return "\n".join(f"{term} = {equivalent}" for term, equivalent in glossary)


def _to_bot(user: int, bot_id: int) -> RedirectResponse:
    """Sayfa yenilenince form yeniden gönderilmesin diye yönlendirilir."""
    return RedirectResponse(f"/bots/{bot_id}?user={user}", status_code=303)
