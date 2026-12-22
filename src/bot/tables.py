"""Excel ve Word tablolarının ortak satır biçimi."""

import re
from collections.abc import Sequence

from bot.document import EMPTY_CELL

NUMERIC_TEXT_RE = re.compile(r"^[\d.,\s%±/-]+$")
"""Yalnız sayıdan oluşan hücre: tablo başlığı sayılmaz."""


def labeled_row(labels: Sequence[str], values: Sequence[str]) -> str:
    """Tablo satırı "Başlık: değer | Başlık: değer"; boş hücre atlanır, başlıksız hücre yalındır.
    Hiç başlığı olmayan satırda aradaki boş hücre "(boş)" yazılır; yoksa etiket sonraki hücrenin
    değerini kendi değeri gibi gösterir."""
    if not any(labels):
        return " | ".join(_with_empty_cells_marked(values))
    return " | ".join(
        f"{label}: {value}" if label else value
        for label, value in zip(labels, values, strict=True)
        if value
    )


def _with_empty_cells_marked(row: Sequence[str]) -> list[str]:
    filled = len(row)
    while filled and not row[filled - 1].strip():
        filled -= 1
    return [cell if cell.strip() else EMPTY_CELL for cell in row[:filled]]
