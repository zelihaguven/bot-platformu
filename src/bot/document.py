"""Belgelerin biçimden bağımsız temsili."""

from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

SECTION_SEPARATOR = " · "
"""Bölüm yolundaki başlıkların ayırıcısı."""
EMPTY_CELL = "(boş)"
"""Boş hücre işareti. Tire gerçek belgede bir değer olabilir; açık bir sözcük boşluğu söyler."""


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True)


class ChunkKind(StrEnum):
    TEXT = "text"
    TABLE_ROW = "table_row"
    CODE = "code"
    FIGURE = "figure"


class Box(FrozenModel):
    """Sayfa üzerinde sol-üst orijinli konum (point)."""

    page: int
    left: float
    top: float
    right: float
    bottom: float
    page_width: float
    page_height: float


class SourceLocation(FrozenModel):
    """PDF'te sayfa ve kutular, Excel'de sayfa adı ve satır; sayfasız metinde bölüm yolu."""

    page: int | None = None
    boxes: tuple[Box, ...] = ()
    band: tuple[float, float] | None = None
    """Yalnız resimden okunan tablo satırının üst ve alt kenarı, sayfanın boyuna oranla. Modelin
    tahminidir: satırı göstermeye yeter, bölüm seçiminde kullanılmaz."""
    sheet: str | None = None
    row: int | None = None
    section: str | None = None


class DocumentMeta(FrozenModel):
    doc_id: str
    title: str
    language: str = "tr"


class Chunk(FrozenModel):
    chunk_id: str
    doc_id: str
    kind: ChunkKind
    text: str
    title: str
    section: str = ""
    location: SourceLocation
    ocr_uncertain: tuple[str, ...] = ()
    numbers_unconfirmed: bool = False
    table_note: str = ""
    """Tablo satırının bağlı olduğu tablo notu ve bölüm etiketi (bölüm adında da geçer)."""
    document_identity: str = ""
    """Belge kimliği: belgenin ilk sayfasında yazan ve sayfalarının çoğunda yinelenen hücreler
    (föyde ürün adı ve ürün kodu; `chunking.document_identity`). Belgenin bütün
    parçalarında aynıdır. Yalnız aramaya girer; cevap modeline, hakeme, doğrulayıcıya ve ekrana
    gitmez."""

    @property
    def embed_text(self) -> str:
        return text_to_search(self.title, self.section, self.document_identity, self.text)


def text_to_search(title: str, section: str, identity: str, text: str) -> str:
    heading = f"{title} | {section}" if section else title
    return "\n".join(part for part in (heading, identity, text) if part)


class ElementKind(StrEnum):
    HEADING = "heading"
    TEXT = "text"
    TABLE_ROW = "table_row"
    CODE = "code"
    FIGURE = "figure"


@dataclass(frozen=True)
class Element:
    kind: ElementKind
    text: str
    location: SourceLocation
    numbers_unconfirmed: bool = False
    """İçindeki bir sayı sayfanın metin katmanında yok, yalnız resimden okundu. False "değer doğru"
    demek değildir: sayı sayfanın başka yerinde geçiyorsa da doğrulanmış sayılır, kaymış satır ya da
    sütun yakalanmaz. Yalnız sesli okunup okunmayacağına karar vermeye yeter."""
    ocr_uncertain: tuple[str, ...] = ()
    level: int | None = None
    """Başlığın düzeyi (1 en üst); biçim düzeyi bildirmiyorsa None."""
    context: str = ""
    """Bölüme eklenen öğeye özgü bağlam (tablo satırının bölüm etiketi ve tablo notu)."""
