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


class SourceLocation(FrozenModel):
    """PDF'te sayfa, Excel'de satır; ikisi de olmayan metnin yeri bölümüdür."""

    page: int | None = None
    band: tuple[float, float] | None = None
    """Yalnız resimden okunan tablo satırının üst ve alt kenarı, sayfanın boyuna oranla. Modelin
    tahminidir: satırı göstermeye yeter."""
    row: int | None = None


class Chunk(FrozenModel):
    text: str
    title: str
    section: str = ""
    location: SourceLocation
    numbers_unconfirmed: bool = False
    document_identity: str = ""
    """Belge kimliği: belgenin ilk sayfasında yazan ve sayfalarının çoğunda yinelenen hücreler
    (föyde ürün adı ve ürün kodu; `chunking.document_identity`). Belgenin bütün
    parçalarında aynıdır. Yalnız aramaya girer; cevap modeline ve ekrana gitmez."""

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


@dataclass(frozen=True)
class Element:
    kind: ElementKind
    text: str
    location: SourceLocation
    numbers_unconfirmed: bool = False
    """İçindeki bir sayı sayfanın metin katmanında yok, yalnız resimden okundu. False "değer doğru"
    demek değildir: sayı sayfanın başka yerinde geçiyorsa da doğrulanmış sayılır, kaymış satır ya da
    sütun yakalanmaz. Yalnız sesli okunup okunmayacağına karar vermeye yeter."""
    level: int | None = None
    """Başlığın düzeyi (1 en üst); biçim düzeyi bildirmiyorsa None."""
