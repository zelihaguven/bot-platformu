"""Excel ve Word tablolarının ortak satır biçimi."""

import re
from collections.abc import Sequence
from itertools import groupby

from bot.document import EMPTY_CELL, Element, ElementKind, SourceLocation

Grid = list[list[str]]
CELL_SEPARATOR = " | "

NUMERIC_TEXT_RE = re.compile(r"^[\d.,\s%±/-]+$")
"""Yalnız sayıdan oluşan hücre: tablo başlığı sayılmaz."""


def labeled_row(labels: Sequence[str], values: Sequence[str]) -> str:
    """Tablo satırı "Başlık: değer | Başlık: değer"; boş hücre atlanır, başlıksız hücre yalındır.
    Hiç başlığı olmayan satırda aradaki boş hücre "(boş)" yazılır; yoksa etiket sonraki hücrenin
    değerini kendi değeri gibi gösterir."""
    if not any(labels):
        return CELL_SEPARATOR.join(_with_empty_cells_marked(values))
    return CELL_SEPARATOR.join(
        f"{label}: {value}" if label else value
        for label, value in zip(labels, values, strict=True)
        if value
    )


def _with_empty_cells_marked(row: Sequence[str]) -> list[str]:
    filled = len(row)
    while filled and not row[filled - 1].strip():
        filled -= 1
    return [cell if cell.strip() else EMPTY_CELL for cell in row[:filled]]


def table_elements(grid: Grid, location: SourceLocation) -> list[Element]:
    """Belge içindeki tablonun satırları; ilk satır başlıksa etiket olur."""
    if not grid:
        return []
    header, rows = grid[0], grid[1:]
    if not _is_header(header, rows):
        header, rows = [], grid
    texts = (labeled_row(header, row) for row in rows)
    return [Element(ElementKind.TABLE_ROW, text, location) for text in texts if text]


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
