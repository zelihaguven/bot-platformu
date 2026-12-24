"""Eski Office dosyalarını ve sunumları Apache Tika'ya okutur. Tika ayrı bir container'dır; adresi
`TIKA_URL` ile verilir. Dosya yalnız oraya gider, Tika dışarıya bir şey yollamaz."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from lxml import etree

from bot.document import Element, ElementKind, SourceLocation
from bot.excel import sheet_elements
from bot.tables import Grid, table_elements

TIKA_KINDS = {".doc", ".xls", ".ppt", ".pptx", ".odt"}
"""RTF yok: Tika tablosunu satırlara ayırmıyor, değer hangi sütunun olduğu bilinmeden kalıyordu."""
_SECONDS = 120.0
_SKIPPED = {"slide-master-content", "package-entry"}
"""Her slaytta yinelenen şablon yazısı ve gömülü dosyalar."""


def read_with_tika(path: Path) -> tuple[list[Element], list[str]]:
    """Öğeler ve uyarılar; uyarı okunamayan içeriği söyler."""
    url = os.environ.get("TIKA_URL")
    if not url:
        raise ValueError(
            f"Bu kurulumda {path.suffix} dosyası okunamıyor, Tika gerekiyor. "
            f"Dosyayı PDF, .docx ya da .xlsx olarak kaydedip yükle: {path.name}"
        )
    try:
        response = httpx.put(f"{url}/tika/xml", content=path.read_bytes(), timeout=_SECONDS)
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        raise ValueError(f"Dosya bozuk ya da şifreli, açılamadı: {path.name}") from error
    except httpx.HTTPError as error:
        raise ValueError(f"Tika cevap vermiyor, biraz sonra yeniden dene: {path.name}") from error
    return parse_xhtml(response.content, path.suffix.lower())


def parse_xhtml(content: bytes, kind: str) -> tuple[list[Element], list[str]]:
    parser = etree.XMLParser(recover=True, resolve_entities=False, huge_tree=True)
    body = etree.fromstring(content, parser).find("{*}body")
    reading = _Reading(sheets=kind == ".xls")
    if body is not None:
        reading.walk(body)
    unread = f"{reading.unread} resim ya da gömülü dosya okunamadı."
    return reading.elements, [unread] if reading.unread else []


@dataclass
class _Reading:
    sheets: bool
    elements: list[Element] = field(default_factory=list)
    unread: int = 0
    slide: int | None = None
    sheet: str = ""
    bands: set[str] = field(default_factory=set)

    def walk(self, parent: Any) -> None:
        for node in parent.iterchildren("*"):
            tag, style = etree.QName(node).localname, node.get("class", "")
            self.unread += (tag == "img") + (style == "package-entry")
            if style in _SKIPPED:
                continue
            if style == "slide-content":
                self.slide = (self.slide or 0) + 1
            if tag == "table":
                self._table(node)
            elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                self._heading(_text(node), int(tag[1]))
            elif tag in ("p", "li"):
                self._line(_text(node), in_band=style in ("header", "footer"))
                self.unread += sum(1 for _ in node.iter("{*}img"))
            else:
                self.walk(node)

    def _heading(self, text: str, level: int) -> None:
        if self.sheets:
            self.sheet = text
            return
        if text:
            self._add(ElementKind.HEADING, text, level)
        if any(char.isdigit() for char in text):
            # Yalnız bölüm adı olsaydı içindeki değer alıntılanamazdı.
            self._add(ElementKind.TEXT, text)

    def _line(self, text: str, *, in_band: bool) -> None:
        """Üst ve alt bilgi her bölüm için yinelenir, bir kez alınır."""
        if not text or in_band and text in self.bands:
            return
        if in_band:
            self.bands.add(text)
        self._add(ElementKind.TEXT, text)

    def _table(self, table: Any) -> None:
        rows = [[_text(cell) for cell in row.iterfind("{*}td")] for row in table.iter("{*}tr")]
        width = max(map(len, rows), default=0)
        grid: Grid = [row + [""] * (width - len(row)) for row in rows]
        if self.sheets:
            # Tika boş satırları atladığı için satır numarası verilmez, yanlış yeri gösterirdi.
            self.elements += sheet_elements(self.sheet, grid, numbered=False)
        else:
            self.elements += table_elements(grid, self._location())

    def _add(self, kind: ElementKind, text: str, level: int | None = None) -> None:
        self.elements.append(Element(kind, text, self._location(), level=level))

    def _location(self) -> SourceLocation:
        return SourceLocation(page=self.slide)


def _text(node: Any) -> str:
    return " ".join("".join(node.itertext()).split())
