"""Sayfanın resmini çizer ve alıntının resimdeki yerini bulur. Belgeyi okuyan `reading.py`dir."""

import io
import math
import re
import threading
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, closing, contextmanager
from ctypes import byref, c_int
from typing import Any, NamedTuple

import pypdfium2
from PIL import Image, ImageOps
from pypdfium2.raw import (
    FPDF_PAGEOBJ_IMAGE,
    FPDF_PAGEOBJ_PATH,
    FPDF_PageToDevice,
    FPDFText_GetUnicode,
)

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

_LINE_END_HYPHEN = "\x02"
"""PDFium satır sonunda sözcüğü bölen tireyi böyle verir; düz metinde ise U+FFFE olarak."""
_PDFIUM = threading.Lock()
"""PDFium aynı anda iki işte kullanılınca çöküyor; dosyayı açmak ve kapatmak da buna dahil."""


class Area(NamedTuple):
    """Sayfa resminde bir dikdörtgen; sol üstten, sayfanın genişliğine ve yüksekliğine oranla."""

    left: float
    top: float
    width: float
    height: float


class Page:
    """Bir PDF sayfasının çizimi."""

    def __init__(self, page: Any, number: int) -> None:
        self._page = page
        self.number = number

    def needs_model(self, letters: int, has_table: bool) -> bool:
        """Sayfanın yazısı yetmiyor mu: `letters` az, resmi ya da `has_table` ile okunamamış çizili
        tablosu var. Çizgisiz tablo fark edilmez."""
        if letters < _MIN_PAGE_LETTERS:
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
        drawn_table = len(long_lines) >= _MIN_COLUMN_LINES and not has_table
        return picture > _MAX_PICTURE or drawn_table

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

    def order(self, blocks: Sequence[Sequence[str]]) -> list[int]:
        """Blokların sayfadaki yazılış sırası. Word'den çıkan PDF'in etiketleri, araya başlık giren
        listeyi tek parça sayıp maddeleri başlıklarından ayırabiliyor. Blok, yalnız bir yerde geçen
        ilk yazısının yerindedir; öyle yazısı yoksa öncekinin ardına bakılır."""
        with _PDFIUM, closing(self._page.get_textpage()) as layer:
            page = _letters(layer.get_text_range())
        places, last = [], -1
        for texts in blocks:
            letters = [text for text in map(_letters, texts) if text]
            only = (page.index(text) for text in letters if page.count(text) == 1)
            after = (at for text in letters if (at := page.find(text, last + 1)) >= 0)
            last = next(only, next(after, last))
            places.append(last)
        return sorted(range(len(places)), key=places.__getitem__)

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


class Pages:
    def __init__(self, document: Any) -> None:
        self._document = document
        with _PDFIUM:
            self._count = len(document)

    def __len__(self) -> int:
        return self._count

    def page(self, number: int) -> AbstractContextManager[Page]:
        """Sayfalar 1'den sayılır."""
        return _page(self._document, number)


@contextmanager
def open_pages(content: bytes) -> Iterator[Pages]:
    with _opened(content) as document:
        yield Pages(document)


@contextmanager
def open_page(pdf: bytes, number: int) -> Iterator[Page]:
    """PDF dosyasının bir sayfası; sayfalar 1'den sayılır."""
    with _opened(pdf) as document, _page(document, number) as page:
        yield page


@contextmanager
def _opened(content: bytes) -> Iterator[Any]:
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


def _letters(text: str) -> str:
    return "".join(char for char in canon_chars(text).casefold() if char.isalnum())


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
