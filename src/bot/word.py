"""Word belgesini (.docx) başlık, paragraf ve tablo satırı olarak okur.

Belge XML'den gezilir: python-docx'in hazır metni içerik denetimlerini, eklenmiş (izlenen)
değişiklikleri ve metin kutularını atlar, içerik sessizce kaybolurdu."""

import re
from collections.abc import Iterator
from itertools import groupby
from pathlib import Path
from typing import Any

from docx import Document

from bot.document import Element, ElementKind, SourceLocation
from bot.tables import NUMERIC_TEXT_RE, labeled_row

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_BREAKS = {f"{_W}tab": " ", f"{_W}br": " ", f"{_W}cr": " ", f"{_W}noBreakHyphen": "-"}
_CONTAINERS = {f"{_W}sdt", f"{_W}sdtContent", f"{_W}ins", f"{_W}moveTo", f"{_W}customXml"}
_SKIPPED = {_FALLBACK, f"{_W}txbxContent", f"{_W}del", f"{_W}moveFrom", f"{_W}pPr"}
_HEADING_STYLE_RE = re.compile(r"heading (\d)|title", re.IGNORECASE)
_LIST_NUMBER_RE = re.compile(r"^\s*(?:\d+|[a-zA-Z])[.)]\s+")


def parse_word(path: Path) -> tuple[list[Element], list[str]]:
    """Öğeler ve uyarılar; uyarı okunamayan içeriği söyler."""
    document = Document(str(path))
    levels = _heading_levels(document)
    elements: list[Element] = []
    for text in _header_texts(document):
        elements.append(_element(ElementKind.TEXT, text))
    body = document.element.body
    for block in _blocks(body):
        if block.tag == f"{_W}tbl":
            elements += _table(block)
        else:
            elements += _paragraph(block, levels)
    images = sum(1 for _ in body.iter(f"{_W}drawing", f"{_W}pict") if _is_image(_))
    return elements, [f"{images} resim okunamadı."] if images else []


def _element(kind: ElementKind, text: str, level: int | None = None) -> Element:
    return Element(kind, text, SourceLocation(), level=level)


def _heading_levels(document: Any) -> dict[str, int]:
    """Stil kimliğinden başlık düzeyine; "Title" en üsttür."""
    levels = {}
    for style in document.styles:
        match = _HEADING_STYLE_RE.fullmatch(style.name or "")
        if match:
            levels[style.style_id] = int(match.group(1) or 0) + 1
    return levels


def _header_texts(document: Any) -> list[str]:
    """Üst ve alt bilgiler; ürün kodu çoğu kez yalnız burada yazar. Yinelenen bir kez alınır."""
    parts = [part for section in document.sections for part in (section.header, section.footer)]
    texts = [_text(paragraph) for part in parts for paragraph in part._element.iter(f"{_W}p")]
    return list(dict.fromkeys(text for text in texts if text))


def _blocks(parent: Any) -> Iterator[Any]:
    for child in parent:
        if child.tag in (f"{_W}p", f"{_W}tbl"):
            yield child
        elif child.tag in _CONTAINERS:
            yield from _blocks(child)


def _pieces(node: Any) -> Iterator[str]:
    for child in node:
        if child.tag in _SKIPPED:
            continue
        if child.tag == f"{_W}t":
            yield child.text or ""
        elif child.tag in _BREAKS:
            yield _BREAKS[child.tag]
        else:
            yield from _pieces(child)


def _text(node: Any) -> str:
    return " ".join("".join(_pieces(node)).split())


def _paragraph(paragraph: Any, levels: dict[str, int]) -> list[Element]:
    text = _text(paragraph)
    style = paragraph.find(f"{_W}pPr/{_W}pStyle")
    level = levels.get(style.get(f"{_W}val")) if style is not None else None
    elements = []
    if text and level is not None:
        elements.append(_element(ElementKind.HEADING, text, level))
    if text and (level is None or re.search(r"\d", _LIST_NUMBER_RE.sub("", text))):
        # Değer taşıyan başlık metin olarak da kalır; yalnız bölüm adı olsaydı alıntılanamazdı.
        elements.append(_element(ElementKind.TEXT, text))
    for box in _text_boxes(paragraph):
        elements += [_element(ElementKind.TEXT, line) for line in map(_text, _blocks(box)) if line]
    return elements


def _text_boxes(node: Any) -> Iterator[Any]:
    """Word her kutuyu iki kez yazar (yeni ve eski biçim); eski kopya atlanır."""
    for child in node:
        if child.tag == f"{_W}txbxContent":
            yield child
        elif child.tag != _FALLBACK:
            yield from _text_boxes(child)


def _cell_text(cell: Any) -> str:
    """Hücrenin bütün paragrafları; iç içe tablo da düz metin olarak girer."""
    return " ".join(text for text in map(_text, cell.iter(f"{_W}p")) if text)


def _table(table: Any) -> list[Element]:
    grid: list[list[str]] = []
    for row in (node for node in table.iter(f"{_W}tr") if _owner(node, "tbl") is table):
        cells: list[str] = []
        for cell in (node for node in row.iter(f"{_W}tc") if _owner(node, "tr") is row):
            span = cell.find(f"{_W}tcPr/{_W}gridSpan")
            merge = cell.find(f"{_W}tcPr/{_W}vMerge")
            text = _cell_text(cell)
            if merge is not None and merge.get(f"{_W}val") != "restart" and grid:
                # Dikey birleşik hücrenin devamı boştur; değeri üst satırdan gelir.
                text = text or (grid[-1][len(cells)] if len(cells) < len(grid[-1]) else "")
            cells += [text] * (int(span.get(f"{_W}val")) if span is not None else 1)
        grid.append(cells)
    if not grid:
        return []
    header, rows = grid[0], grid[1:]
    if not _is_header(header, rows):
        header, rows = [], grid
    texts = (labeled_row(header, row) for row in rows)
    return [_element(ElementKind.TABLE_ROW, text) for text in texts if text]


def _owner(node: Any, tag: str) -> Any:
    return next(node.iterancestors(f"{_W}{tag}"), None)


def _is_header(header: list[str], rows: list[list[str]]) -> bool:
    """Hücre sayısı tutmayan ya da değer taşıyan ilk satır başlık sayılmaz: etiketler kayardı.
    İki sütunlu "Ad | değer" formunda ilk satır da bir kayıttır."""
    distinct = [text for text, _ in groupby(header)]
    return (
        bool(rows)
        and len(distinct) > 2
        and all(cell and not NUMERIC_TEXT_RE.match(cell) for cell in header)
        and all(len(row) == len(header) for row in rows)
    )


def _is_image(node: Any) -> bool:
    if next(node.iterancestors(_FALLBACK), None) is not None:
        return False
    return any(child.tag.rsplit("}", 1)[-1] in ("blip", "imagedata") for child in node.iter())
