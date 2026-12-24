"""Metin ve Markdown dosyasını başlık, satır ve tablo satırı olarak okur."""

import re
from collections.abc import Iterator
from itertools import groupby
from pathlib import Path

from bot.document import Element, ElementKind, SourceLocation
from bot.tables import table_elements

_HEADING_RE = re.compile(r"(#{1,6})\s+(.+?)[\s#]*")
_TABLE_LINE_RE = re.compile(r"\|.+\|")
_TABLE_RULE_RE = re.compile(r"\|(?:\s*:?-+:?\s*\|)+")
_CELL_END_RE = re.compile(r"(?<!\\)\|")
_FENCES = ("```", "~~~")
_PICTURE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_NOWHERE = SourceLocation()


def parse_plain(path: Path) -> tuple[list[Element], list[str]]:
    """Öğeler ve uyarılar; uyarı okunamayan içeriği söyler."""
    text = _decoded(path.read_bytes())
    elements = []
    for is_table, lines in groupby(_marked_lines(text), key=lambda line: line[0] == "table"):
        if is_table:
            rows = [line for _, line in lines if not _TABLE_RULE_RE.fullmatch(line)]
            grid = [[_cell(cell) for cell in _CELL_END_RE.split(row[1:-1])] for row in rows]
            elements += table_elements(grid, _NOWHERE)
        else:
            elements += [element for kind, line in lines for element in _line(kind, line)]
    pictures = len(_PICTURE_RE.findall(text))
    return elements, [f"{pictures} resim okunamadı."] if pictures else []


def _decoded(content: bytes) -> str:
    """Windows'un eski Not Defteri Türkçeyi UTF-8 değil cp1254 ya da UTF-16 ile yazar."""
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16", errors="replace")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1254", errors="replace")
    if "\0" in text:
        raise ValueError("Bu bir metin dosyası değil.")
    return text


def _marked_lines(text: str) -> Iterator[tuple[str, str]]:
    """Dolu satırlar ve türleri. Kod bloğundaki "#" başlık, "|" tablo değildir."""
    in_code = False
    for line in map(str.strip, text.splitlines()):
        if line.startswith(_FENCES):
            in_code = not in_code
        elif line:
            is_table = not in_code and _TABLE_LINE_RE.fullmatch(line)
            yield "code" if in_code else "table" if is_table else "text", line


def _line(kind: str, line: str) -> Iterator[Element]:
    heading = _HEADING_RE.fullmatch(line) if kind == "text" else None
    if heading is None:
        yield Element(ElementKind.TEXT, line, _NOWHERE)
        return
    marks, title = heading.groups()
    yield Element(ElementKind.HEADING, title, _NOWHERE, level=len(marks))
    if re.search(r"\d", title):
        # Değer taşıyan başlık metin olarak da kalır; yalnız bölüm adı olsaydı alıntılanamazdı.
        yield Element(ElementKind.TEXT, title, _NOWHERE)


def _cell(text: str) -> str:
    return text.strip().replace("\\|", "|")
