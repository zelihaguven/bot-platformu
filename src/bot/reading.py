"""PDF'i sayfa sayfa öğelere çevirir. Sayfayı kimin okuyacağı değiştirilebilir."""

import io
import math
import re
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from ctypes import byref, c_int
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple, Protocol

import pypdfium2
from pypdfium2.raw import FPDF_PageToDevice, FPDFText_GetUnicode

from bot.document import Element, ElementKind, SourceLocation
from bot.text import canon_chars

_MAX_IMAGE_SIDE = 2576
_MAX_IMAGE_PIXELS = 3_600_000
"""Claude'un küçültmeden baktığı en büyük resim; fazlası sunucuda küçülür, küçük yazı bozulur."""
_FINE = 1_000_000
"""Sayfadaki yer tam sayıyla hesaplanıyor; büyük ölçek yuvarlama hatasını yok eder."""
_MIN_PAGE_LETTERS = 200
"""Bundan az harf veren sayfa büyük olasılıkla resimdir; deneme belgelerinde böyle ayrıldı."""
_HEADING_RE = re.compile(
    r"\d+(?:\.\d+)+\.?\s+[^\W\d_][^.]{2,70}|\d+\.\s+[^\Wa-zçğıöşü\d_]{2}[^.a-z]{1,70}"
)


_PAGES_AT_ONCE = 6
"""Görsel modele aynı anda giden sayfa. Servisin sınırı ölçülmedi; ilk gerçek yüklemede bakılır."""

_PDFIUM = threading.Lock()
"""PDFium aynı anda iki işte kullanılınca çöküyor; dosyayı açmak ve kapatmak da buna dahil."""


class Area(NamedTuple):
    """Sayfa resminde bir dikdörtgen; sol üstten, sayfanın genişliğine ve yüksekliğine oranla."""

    left: float
    top: float
    width: float
    height: float


class Page:
    """Bir PDF sayfası: metin katmanı ve istenirse resmi."""

    def __init__(self, page: Any, number: int) -> None:
        self._page = page
        self.number = number

    def text(self) -> str:
        with _PDFIUM, closing(self._page.get_textpage()) as layer:
            text: str = layer.get_text_range()
        return text.replace("\0", "")

    def size(self) -> tuple[float, float]:
        with _PDFIUM:
            width, height = self._page.get_size()
        return width, height

    def find(self, quote: str) -> list[Area]:
        """Alıntının metin katmanındaki yeri, satır satır. Sayfada yoksa ya da birden çok yerde
        geçiyorsa boş: yanlış yeri göstermek, hiç göstermemekten kötüdür."""
        with _PDFIUM, closing(self._page.get_textpage()) as layer:
            places = _places(layer, quote)
            if len(places) != 1:
                return []
            start, count = places[0]
            rectangles = [layer.get_rect(index) for index in range(layer.count_rects(start, count))]
            return [self._area(*rectangle) for rectangle in rectangles]

    def _area(self, left: float, bottom: float, right: float, top: float) -> Area:
        """PDF koordinatından resimdeki yere; döndürülmüş ve kırpılmış sayfayı PDFium hesaplar."""
        corners = []
        for x, y in ((left, bottom), (right, top)):
            across, down = c_int(), c_int()
            FPDF_PageToDevice(self._page, 0, 0, _FINE, _FINE, 0, x, y, byref(across), byref(down))
            corners.append((across.value / _FINE, down.value / _FINE))
        (x1, y1), (x2, y2) = corners
        return Area(min(x1, x2), min(y1, y2), abs(x1 - x2), abs(y1 - y2))

    def image(self) -> bytes:
        """Sayfanın PNG resmi; görsel modele gönderilecek olan budur."""
        width, height = self.size()
        scale = min(
            _MAX_IMAGE_SIDE / max(width, height), math.sqrt(_MAX_IMAGE_PIXELS / (width * height))
        )
        buffer = io.BytesIO()
        with _PDFIUM, closing(self._page.render(scale=scale)) as bitmap:
            picture = bitmap.to_pil().copy()
        picture.save(buffer, format="PNG")
        return buffer.getvalue()


@dataclass(frozen=True)
class ReadPage:
    number: int
    elements: list[Element]
    complete: bool
    """False ise sayfada okuyucunun göremediği içerik kalmış olabilir."""


class PageReader(Protocol):
    """Görsel model okuyucusu da bu işlevi sağlar; yükleme kodu değişmez."""

    def read(self, page: Page) -> ReadPage:
        """Aynı anda birkaç sayfa için çağrılır."""
        ...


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


def read_pdf(path: Path, reader: PageReader) -> list[ReadPage]:
    """Sayfalar birlikte okunur, sırayla döner. Biri hata verirse sırada bekleyenler okunmaz."""
    with _opened(path) as pdf:

        def read(number: int) -> ReadPage:
            with _page(pdf, number) as page:
                return reader.read(page)

        with _PDFIUM:
            count = len(pdf)
        pool = ThreadPoolExecutor(_PAGES_AT_ONCE)
        try:
            return list(pool.map(read, range(1, count + 1)))
        finally:
            pool.shutdown(cancel_futures=True)


@contextmanager
def open_page(pdf: bytes, number: int) -> Iterator[Page]:
    """PDF dosyasının bir sayfası; sayfalar 1'den sayılır."""
    with _opened(pdf) as document, _page(document, number) as page:
        yield page


@contextmanager
def _opened(source: Path | bytes) -> Iterator[Any]:
    with _PDFIUM:
        document = pypdfium2.PdfDocument(source)
    try:
        yield document
    finally:
        with _PDFIUM:
            document.close()


@contextmanager
def _page(document: Any, number: int) -> Iterator[Page]:
    with _PDFIUM:
        page = document[number - 1]
    try:
        yield Page(page, number)
    finally:
        with _PDFIUM:
            page.close()


def _places(layer: Any, quote: str) -> list[tuple[int, int]]:
    """Alıntının geçtiği yerler: ilk karakterin sırası ve karakter sayısı."""
    plain, origin = "", []
    for index in range(layer.count_chars()):
        shown = canon_chars(chr(FPDFText_GetUnicode(layer, index))).casefold()
        plain += shown
        origin += [index] * len(shown)
    words = canon_chars(quote).casefold().split()
    if not words:
        return []
    # Sözcüğün ya da sayının ortasından başlayıp bitemez: "15 mm" içinde "5 mm" yoktur.
    pattern = r"(?<!\w)(?<!\d[.,])" + r"\s+".join(map(re.escape, words)) + r"(?!\w)(?![.,]\d)"
    return [
        (origin[match.start()], origin[match.end() - 1] - origin[match.start()] + 1)
        for match in re.finditer(pattern, plain)
    ]
