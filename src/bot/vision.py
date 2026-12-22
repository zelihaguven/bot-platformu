"""Sayfayı resminden okuyan okuyucu: tablo satırları başlıklarıyla, okunamayan yer işaretli."""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from bot.document import Element, ElementKind, SourceLocation
from bot.model import ImageModel, OpenRouter, OpenRouterClient, ReplyIncomplete
from bot.reading import Page, PageReader, ReadPage, TextLayerReader
from bot.tables import labeled_row
from bot.text import numbers_in

_PROMPT = Path(__file__).parent / "prompts" / "page.md"
_UNREAD_MARK = "(okunamadı)"
_DEFAULT_MODEL = "anthropic/claude-sonnet-5.6"


def page_reader() -> PageReader:
    """Anahtar varsa resimli ve tablolu sayfayı görsel model okur, yoksa yalnız metin katmanı."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        return TextLayerReader()
    return SparingReader(
        VisionReader(OpenRouter(OpenRouterClient(httpx.Client(), key), _DEFAULT_MODEL))
    )


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["heading", "text", "table"]
    text: str
    header: list[str]
    rows: list[list[str]]


class _PageReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    blocks: list[_Block]
    fully_read: bool


class VisionReader:
    def __init__(self, model: ImageModel) -> None:
        self._model = model
        self._prompt = _PROMPT.read_text(encoding="utf-8")

    def read(self, page: Page) -> ReadPage:
        """Yarım ya da bozuk cevapta sayfa okunmamış sayılır. Servise ulaşılamazsa hata yükselir:
        belge yarım yazılmaz."""
        try:
            reply = _PageReply.model_validate_json(
                self._model.read_image(self._prompt, page.image(), _PageReply.model_json_schema())
            )
        except (ReplyIncomplete, ValidationError):
            return ReadPage(page.number, [], complete=False)
        location = SourceLocation(page=page.number)
        written = numbers_in(page.text())
        elements = [
            Element(kind, line, location, numbers_unconfirmed=not numbers_in(line) <= written)
            for block in reply.blocks
            for kind, line in _lines(block)
        ]
        unread = any(_UNREAD_MARK in element.text for element in elements)
        return ReadPage(page.number, elements, complete=reply.fully_read and not unread)


class SparingReader:
    """Metin katmanı yeten sayfa modele gitmez."""

    def __init__(self, eyes: PageReader) -> None:
        self._eyes = eyes
        self._text = TextLayerReader()

    def read(self, page: Page) -> ReadPage:
        return (self._eyes if page.needs_model() else self._text).read(page)


def _lines(block: _Block) -> Iterator[tuple[ElementKind, str]]:
    if block.kind == "table":
        for row in block.rows:
            # Hücre sayısı tutmayan satırda değer yanlış başlığın altına düşerdi.
            header = block.header if len(block.header) == len(row) else []
            if any(row):
                yield ElementKind.TABLE_ROW, labeled_row(header, row)
    elif block.text.strip():
        kind = ElementKind.HEADING if block.kind == "heading" else ElementKind.TEXT
        yield kind, block.text.strip()
