"""PDF'i sayfa sayfa öğelere çevirir. Sayfayı kimin okuyacağı değiştirilebilir."""

import io
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import pypdfium2

from bot.document import Element, ElementKind, SourceLocation

_MAX_IMAGE_SIDE = 2576
_MAX_IMAGE_PIXELS = 3_600_000
"""Claude'un küçültmeden baktığı en büyük resim; fazlası sunucuda küçülür, küçük yazı bozulur."""
_MIN_PAGE_LETTERS = 200
"""Bundan az harf veren sayfa büyük olasılıkla resimdir; deneme belgelerinde böyle ayrıldı."""
_HEADING_RE = re.compile(
    r"\d+(?:\.\d+)+\.?\s+[^\W\d_][^.]{2,70}|\d+\.\s+[^\Wa-zçğıöşü\d_]{2}[^.a-z]{1,70}"
)


class Page:
    """Bir PDF sayfası: metin katmanı ve istenirse resmi."""

    def __init__(self, page: Any, number: int) -> None:
        self._page = page
        self.number = number

    def text(self) -> str:
        text: str = self._page.get_textpage().get_text_range()
        return text.replace("\0", "")

    def image(self) -> bytes:
        """Sayfanın PNG resmi; görsel modele gönderilecek olan budur."""
        width, height = self._page.get_size()
        scale = min(
            _MAX_IMAGE_SIDE / max(width, height), math.sqrt(_MAX_IMAGE_PIXELS / (width * height))
        )
        buffer = io.BytesIO()
        self._page.render(scale=scale).to_pil().save(buffer, format="PNG")
        return buffer.getvalue()


@dataclass(frozen=True)
class ReadPage:
    number: int
    elements: list[Element]
    complete: bool
    """False ise sayfada okuyucunun göremediği içerik kalmış olabilir."""


class PageReader(Protocol):
    """Görsel model okuyucusu da bu işlevi sağlar; yükleme kodu değişmez."""

    def read(self, page: Page) -> ReadPage: ...


class TextLayerReader:
    """Yalnız PDF'in metin katmanını okur. Resim sayfaları eksik diye işaretler."""

    def read(self, page: Page) -> ReadPage:
        lines = [line.strip() for line in page.text().splitlines()]
        elements = [
            Element(
                kind=ElementKind.HEADING if _HEADING_RE.fullmatch(line) else ElementKind.TEXT,
                text=line,
                location=SourceLocation(page=page.number),
            )
            for line in lines
            if line
        ]
        letters = sum(len("".join(line.split())) for line in lines)
        return ReadPage(page.number, elements, complete=letters >= _MIN_PAGE_LETTERS)


def page_image(pdf: bytes, number: int) -> bytes:
    """PDF dosyasının bir sayfasının PNG resmi; sayfalar 1'den sayılır."""
    with pypdfium2.PdfDocument(pdf) as document:
        return Page(document[number - 1], number).image()


def read_pdf(path: Path, reader: PageReader) -> Iterator[ReadPage]:
    with pypdfium2.PdfDocument(path) as pdf:
        for number in range(1, len(pdf) + 1):
            yield reader.read(Page(pdf[number - 1], number))
