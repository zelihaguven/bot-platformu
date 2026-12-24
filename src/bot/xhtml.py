"""Tika'nın XHTML çıktısını belge öğelerine çevirir."""

import re
from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from bot.document import Element, ElementKind, SourceLocation
from bot.excel import sheet_elements
from bot.tables import Grid, labeled_row, table_elements

SHEET_KINDS = {".xls", ".xlsx", ".xlsm"}
_NUMBERED_KIND = ".xls"
"""Tika yalnız eski Excel'de boş satırları doğru yerinde veriyor; öbürlerinde satır numarası
yazılmaz, yanlış yeri gösterirdi."""
_SKIPPED = {"slide-master-content", "package-entry", "embedded", "annotation"}
"""Her slaytta yinelenen şablon yazısı, gömülü dosyalar ve PDF bağlantılarının adresleri."""
_HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
_BLOCKS = {"p", "div", "table", "ul", "ol", "li", "dl", "dt", "dd", *_HEADINGS}
_PDF_HEADING_RE = re.compile(
    r"\d+(?:\.\d+)+\.?\s+[^\W\d_][^.]{2,70}|\d+\.\s+[^\Wa-zçğıöşü\d_]{2}[^.a-z]{1,70}"
)
"""Etiketsiz PDF'te başlık olduğu söylenmez, numarasından anlaşılır."""
_SECTION_NUMBER_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*|[a-zA-Z])[.)]?\s+")
_MAX_SPAN = 100
_LINE_END_HYPHEN_RE = re.compile(r"(?<=[^\W\d_])-[ \t]*\n\s*(?=[a-zçğıöşü])")


@dataclass(frozen=True)
class Block:
    """Paragraf, başlık ya da bütün tablo."""

    elements: list[Element]
    written: list[str]
    """Belgede yazdığı haliyle; tabloda hücre hücre."""


@dataclass
class Read:
    blocks: list[Block] = field(default_factory=list)

    @property
    def elements(self) -> list[Element]:
        return [element for block in self.blocks for element in block.elements]

    @property
    def text(self) -> str:
        return "\n".join(text for block in self.blocks for text in block.written)

    @property
    def has_table(self) -> bool:
        return any(
            element.kind is ElementKind.TABLE_ROW
            for block in self.blocks
            for element in block.elements
        )


@dataclass(frozen=True)
class Parsed:
    pages: list[Read]
    """Sayfası olmayan belgede tek öğe."""
    pictures: int
    """Okunmayan resim ve gömülü dosya."""


def parse_xhtml(content: bytes, kind: str, keeps_blank_rows: bool = False) -> Parsed:
    parser = etree.XMLParser(recover=True, resolve_entities=False, huge_tree=True)
    root = etree.fromstring(content, parser)
    body = root.find("{*}body") if root is not None else None
    walker = _Walker(kind, numbered=kind == _NUMBERED_KIND and keeps_blank_rows)
    if body is not None:
        walker.walk(body)
    return Parsed(walker.pages, walker.pictures)


class _Walker:
    def __init__(self, kind: str, *, numbered: bool) -> None:
        self._numbered = numbered
        self._kind = kind
        self.pages = [Read()]
        self.pictures = 0
        self._page: int | None = None
        self._sheet = ""
        self._bands: set[str] = set()

    def walk(self, node: Any, *, in_list: bool = False) -> None:
        """Bloklar sırayla gezilir; aralarındaki yazı, etiketi ne olursa olsun satırdır."""
        band = node.get("class") in ("header", "footer")
        inline = node.text or ""
        for child in node.iterchildren():
            tag = etree.QName(child).localname if isinstance(child.tag, str) else ""
            if tag in _BLOCKS or child.find(".//{*}p") is not None:
                self._line(inline, band=band, in_list=in_list)
                inline = ""
                self._block(child, tag, in_list=in_list or tag == "li")
            elif tag:
                self.pictures += sum(1 for _ in child.iter("{*}img"))
                inline += "\n" if tag == "br" else "".join(child.itertext())
            inline += child.tail or ""
        self._line(inline, band=band, in_list=in_list)

    def _block(self, node: Any, tag: str, *, in_list: bool) -> None:
        style = node.get("class", "")
        if style in _SKIPPED:
            self.pictures += style == "package-entry"
            return
        if style in ("page", "slide-content"):
            self._page = (self._page or 0) + 1
            if self._page > 1:
                self.pages.append(Read())
        if tag == "table":
            self._table(node)
        elif tag in _HEADINGS:
            self._heading(_text("".join(node.itertext())), int(tag[1]))
        else:
            self.walk(node, in_list=in_list)

    def _heading(self, text: str, level: int) -> None:
        if self._kind in SHEET_KINDS:
            self._sheet = text
            return
        if not text:
            return
        location = SourceLocation(page=self._page)
        elements = [Element(ElementKind.HEADING, text, location, level=level)]
        if any(char.isdigit() for char in _SECTION_NUMBER_RE.sub("", text)):
            # Yalnız bölüm adı olsaydı içindeki değer alıntılanamazdı.
            elements.append(Element(ElementKind.TEXT, text, location))
        self.pages[-1].blocks.append(Block(elements, [text]))

    def _line(self, raw: str, *, band: bool, in_list: bool) -> None:
        """Üst ve alt bilgi Word'de her bölüm için yinelenir, bir kez alınır."""
        text = _text(raw)
        if not text or band and text in self._bands:
            return
        if band:
            self._bands.add(text)
        lines = raw.splitlines() if self._kind == ".pdf" and not in_list else []
        paragraph: list[str] = []
        for line in lines or [raw]:
            if lines and _PDF_HEADING_RE.fullmatch(_text(line)):
                self._add(ElementKind.TEXT, "\n".join(paragraph))
                self._add(ElementKind.HEADING, line)
                paragraph = []
            else:
                paragraph.append(line)
        self._add(ElementKind.TEXT, "\n".join(paragraph))

    def _add(self, kind: ElementKind, raw: str) -> None:
        if text := _text(raw):
            element = Element(kind, text, SourceLocation(page=self._page))
            self.pages[-1].blocks.append(Block([element], [text]))

    def _table(self, table: Any) -> None:
        rows = list(table.iter("{*}tr"))
        self.pictures += sum(1 for _ in table.iter("{*}img"))
        grid = _grid(rows)
        location = SourceLocation(page=self._page)
        even = len(set(map(len, grid))) == 1
        if self._kind in SHEET_KINDS:
            width = max(map(len, grid), default=0)
            grid = [row + [""] * (width - len(row)) for row in grid]
            found = sheet_elements(self._sheet, grid, numbered=self._numbered)
        elif even and len(rows) > 1 and rows[0].find("{*}td") is None:
            texts = (labeled_row(grid[0], row) for row in grid[1:] if any(row))
            found = [Element(ElementKind.TABLE_ROW, text, location) for text in texts]
        else:
            # Tika Word'de yana birleşik hücreyi tek hücre verir: satırlar eşit değilse hangi
            # değerin hangi sütunda olduğu bilinmez, sütun adı yazılmaz.
            found = table_elements(grid, location)
        cells = list(dict.fromkeys(cell for row in grid for cell in row if cell))
        self.pages[-1].blocks.append(Block(found, cells))


def _grid(rows: list[Any]) -> Grid:
    """Birleşik hücrenin değeri kapladığı her hücrede yinelenir."""
    taken: dict[tuple[int, int], str] = {}
    for at, row in enumerate(rows):
        column = 0
        for cell in row.iterchildren("{*}td", "{*}th"):
            while (at, column) in taken:
                column += 1
            text = _text("".join(cell.itertext()))
            down, across = (
                min(int(cell.get(name, "1")), _MAX_SPAN) for name in ("rowspan", "colspan")
            )
            for y in range(at, min(at + max(down, 1), len(rows))):
                for x in range(column, column + max(across, 1)):
                    taken[y, x] = text
    widths = [max((x + 1 for at, x in taken if at == y), default=0) for y in range(len(rows))]
    return [[taken.get((y, x), "") for x in range(width)] for y, width in enumerate(widths)]


def _text(raw: str) -> str:
    """Satır sonunda tireyle bölünen sözcük birleşir ("bıça-ğın"); "KN-4417" gibi kod değişmez."""
    return " ".join(_LINE_END_HYPHEN_RE.sub("", raw).split())
