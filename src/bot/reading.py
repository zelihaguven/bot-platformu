"""PDF'i sayfa sayfa öğelere çevirir. Sayfayı kimin okuyacağı değiştirilebilir."""

import io
import math
import re
import threading
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from ctypes import byref, c_int
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple, Protocol

import pypdfium2
from PIL import Image, ImageOps
from pypdfium2.raw import (
    FPDF_PAGEOBJ_IMAGE,
    FPDF_PAGEOBJ_PATH,
    FPDF_PageToDevice,
    FPDFText_GetUnicode,
)

from bot.document import Element, ElementKind, SourceLocation
from bot.text import canon_chars

PAGE_KINDS = (".pdf", ".png", ".jpg", ".jpeg", ".webp")
"""Sayfa resmi gösterilebilen dosyalar. Resim dosyası tek sayfalık PDF gibi açılır."""
_PICTURE_STARTS = (b"\x89PNG", b"\xff\xd8\xff", b"RIFF")
_MAX_IMAGE_SIDE = 2576
_MAX_IMAGE_PIXELS = 3_600_000
"""Claude'un küçültmeden baktığı en büyük resim; fazlası sunucuda küçülür, küçük yazı bozulur."""
_FINE = 1_000_000
"""Sayfadaki yer tam sayıyla hesaplanıyor; büyük ölçek yuvarlama hatasını yok eder."""
_MIN_PAGE_LETTERS = 200
"""Bundan az harf veren sayfa büyük olasılıkla resimdir; deneme belgelerinde böyle ayrıldı."""
_PAGE_EDGE = 0.13
"""Sayfanın üst ve alt payı. Logo ve antet çizgisi buradadır, sayfanın içeriği sayılmaz."""
_MAX_PICTURE = 0.05
_MIN_COLUMN_LINE = 0.05
_MIN_COLUMN_LINES = 3
"""Sayfaya oranla resim alanı ve dikey çizgi boyu. 362 gerçek kılavuz sayfasında gözle bakılarak
seçildi: metin sayılan 91 sayfanın hiçbirinde tablo ya da okunması gereken resim yok."""
_HEADING_RE = re.compile(
    r"\d+(?:\.\d+)+\.?\s+[^\W\d_][^.]{2,70}|\d+\.\s+[^\Wa-zçğıöşü\d_]{2}[^.a-z]{1,70}"
)


_LINE_END_HYPHEN = "\x02"
"""PDFium satır sonunda sözcüğü bölen tireyi böyle verir; düz metinde ise U+FFFE olarak."""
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
        text = text.replace("\0", "").replace("\ufffe", _LINE_END_HYPHEN)
        return "".join(_without_line_end_hyphens(text))

    def needs_model(self) -> bool:
        """Metin katmanı yetmiyor mu: yazısı az, resmi ya da çizgili tablosu var. Tablonun yazısı
        katmandan okunur ama hangi sütunda durduğu kaybolur. Çizgisiz tablo fark edilmez."""
        if sum(len(word) for word in self.text().split()) < _MIN_PAGE_LETTERS:
            return True
        width, height = self.size()
        picture = 0.0
        column_lines: Counter[int] = Counter()
        with _PDFIUM:
            for item in self._page.get_objects([FPDF_PAGEOBJ_IMAGE, FPDF_PAGEOBJ_PATH]):
                left, bottom, right, top = item.get_bounds()
                left, right = (min(max(x / width, 0), 1) for x in (left, right))
                bottom, top = (min(max(y / height, 0), 1) for y in (bottom, top))
                if not _PAGE_EDGE < (bottom + top) / 2 < 1 - _PAGE_EDGE:
                    continue
                if item.type == FPDF_PAGEOBJ_IMAGE:
                    picture += (right - left) * (top - bottom)
                else:
                    # Hücre kutusunun iki kenarı da çizgidir; ince çizgide ikisi aynı yere düşer.
                    for x in {round(left * 100), round(right * 100)}:
                        column_lines[x] += round((top - bottom) * 1000)
        long_lines = [x for x, length in column_lines.items() if length >= _MIN_COLUMN_LINE * 1000]
        return picture > _MAX_PICTURE or len(long_lines) >= _MIN_COLUMN_LINES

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
    """Yalnız PDF'in metin katmanını okur. Resimli ve tablolu sayfayı eksik diye işaretler."""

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
        return ReadPage(page.number, elements, complete=not page.needs_model())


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
    content = source.read_bytes() if isinstance(source, Path) else source
    picture = _picture(content) if content.startswith(_PICTURE_STARTS) else None
    with _PDFIUM:
        document = _one_page(picture) if picture else pypdfium2.PdfDocument(content)
    try:
        yield document
    finally:
        with _PDFIUM:
            document.close()


def _picture(content: bytes) -> Image.Image:
    """Telefon fotoğrafı yan kaydedilir, yönü ayrıca yazar; burada düzeltilir."""
    try:
        with Image.open(io.BytesIO(content)) as picture:
            upright = ImageOps.exif_transpose(picture).convert("RGBA")
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise pypdfium2.PdfiumError(f"Resim açılamadı: {error}") from error
    paper = Image.new("RGBA", upright.size, "white")
    return Image.alpha_composite(paper, upright).convert("RGB")


def _one_page(picture: Image.Image) -> Any:
    document = pypdfium2.PdfDocument.new()
    width, height = picture.size
    page = document.new_page(width, height)
    placed = pypdfium2.PdfImage.new(document)
    with closing(pypdfium2.PdfBitmap.from_pil(picture)) as bitmap:
        placed.set_bitmap(bitmap)
    placed.set_matrix(pypdfium2.PdfMatrix().scale(width, height))
    page.insert_obj(placed)
    page.gen_content()
    page.close()
    return document


@contextmanager
def _page(document: Any, number: int) -> Iterator[Page]:
    with _PDFIUM:
        page = document[number - 1]
    try:
        yield Page(page, number)
    finally:
        with _PDFIUM:
            page.close()


def _without_line_end_hyphens(chars: str) -> list[str]:
    """Satır sonunda tireyle bölünen sözcük birleşir ("bıça-ğın"). Arkasından küçük harf gelmiyorsa
    tire kalır: "KN-4417" gibi bir kod değişmemeli. Karakterlerin sırası korunur."""
    return [
        char if char != _LINE_END_HYPHEN else "" if following.islower() else "-"
        for char, following in zip(chars, chars[1:] + " ", strict=False)
    ]


def _places(layer: Any, quote: str) -> list[tuple[int, int]]:
    """Alıntının geçtiği yerler: ilk karakterin sırası ve karakter sayısı."""
    plain, origin = "", []
    chars = "".join(chr(FPDFText_GetUnicode(layer, n)) for n in range(layer.count_chars()))
    for index, char in enumerate(_without_line_end_hyphens(chars)):
        shown = canon_chars(char).casefold()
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
