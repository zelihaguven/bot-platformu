"""Cevabın dayandığı belge parçasının sağda açılan görünümü."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

import psycopg
from psycopg.rows import class_row

from bot.answering import Source
from bot.reading import page_image

_ROWS_AROUND = 20
"""Excel sayfası çok uzun olabilir; kaynak satırın yalnız çevresi açılır."""


@dataclass(frozen=True)
class Piece:
    text: str
    marked: bool


@dataclass(frozen=True)
class Passage:
    heading: str
    pieces: list[Piece]


@dataclass(frozen=True)
class Row:
    number: int
    names: tuple[str, ...]
    values: tuple[str, ...]
    marked: bool


@dataclass(frozen=True)
class Part:
    """Belgenin tek sayfası, bölümü ya da Excel sayfası."""

    title: str
    place: str
    passages: list[Passage]
    rows: list[Row]
    previous: int | None
    next: int | None
    """Komşu yerlerden birer parça; ikisi de `read_part`a verilebilir."""
    pictured: int | None
    """PDF sayfasıysa resmi bu parçayla `read_page_image`dan istenir."""


def read_part(
    db: psycopg.Connection, user_id: int, bot_id: int, chunk_id: int, quotes: Sequence[str]
) -> Part:
    """Parçanın durduğu yerin tamamı. Alıntılar işaretlenir."""
    with db.cursor(row_factory=class_row(Source)) as cursor:
        sources = cursor.execute(
            """SELECT d.title, c.page, c.section, c.sheet_row, c.content AS text,
                      c.document_id, c.id AS chunk_id, c.numbers_unconfirmed
               FROM chunks t
               JOIN chunks c USING (document_id)
               JOIN documents d ON d.id = document_id
               WHERE t.id = %(chunk)s
                 AND document_id IN (SELECT searchable_documents(%(user)s, %(bot)s))
                 AND c.page IS NOT DISTINCT FROM t.page
                 AND (t.page IS NOT NULL OR c.section = t.section)
                 AND (t.sheet_row IS NULL OR abs(c.sheet_row - t.sheet_row) <= %(around)s)
               ORDER BY c.id""",
            {"chunk": chunk_id, "user": user_id, "bot": bot_id, "around": _ROWS_AROUND},
        ).fetchall()
    if not sources:
        raise PermissionError("Bu belge yok ya da sana açık değil")
    here = next(source for source in sources if source.chunk_id == chunk_id)
    previous, following = _neighbours(db, here)
    in_sheet = here.sheet_row is not None
    return Part(
        here.title,
        here.section if in_sheet else here.place,
        [] if in_sheet else _passages(sources, quotes),
        [_row(source, source is here and bool(quotes)) for source in sources] if in_sheet else [],
        previous,
        following,
        chunk_id if here.page is not None and _has_pdf(db, here.document_id) else None,
    )


def read_page_image(db: psycopg.Connection, user_id: int, bot_id: int, chunk_id: int) -> bytes:
    """Parçanın durduğu PDF sayfasının resmi; kişiye bu botta açık olmayan belgeninki verilmez."""
    row = db.execute(
        """SELECT f.content, c.page
           FROM chunks c JOIN document_files f USING (document_id)
           WHERE c.id = %(chunk)s AND c.page IS NOT NULL AND lower(f.name) LIKE '%%.pdf'
             AND document_id IN (SELECT searchable_documents(%(user)s, %(bot)s))""",
        {"chunk": chunk_id, "user": user_id, "bot": bot_id},
    ).fetchone()
    if row is None:
        raise PermissionError("Bu sayfanın resmi yok ya da sana açık değil")
    return page_image(row[0], row[1])


def _has_pdf(db: psycopg.Connection, document_id: int) -> bool:
    found = db.execute(
        "SELECT FROM document_files WHERE document_id = %s AND lower(name) LIKE '%%.pdf'",
        (document_id,),
    ).fetchone()
    return found is not None


def _neighbours(db: psycopg.Connection, here: Source) -> tuple[int | None, int | None]:
    row = db.execute(
        "SELECT max(id) FILTER (WHERE id < %(chunk)s), min(id) FILTER (WHERE id > %(chunk)s) "
        "FROM chunks WHERE document_id = %(document)s "
        "AND (page IS DISTINCT FROM %(page)s OR (page IS NULL AND section <> %(section)s))",
        {
            "chunk": here.chunk_id,
            "document": here.document_id,
            "page": here.page,
            "section": here.section,
        },
    ).fetchone()
    assert row is not None
    return row[0], row[1]


def _passages(sources: Sequence[Source], quotes: Sequence[str]) -> list[Passage]:
    passages: list[Passage] = []
    heading = ""
    for source in sources:
        shown = source.section if source.section != heading else ""
        heading = source.section
        passages.append(Passage(shown, _mark(source.text, quotes)))
    return passages


def _mark(text: str, quotes: Sequence[str]) -> list[Piece]:
    patterns = [r"\s+".join(map(re.escape, quote.split())) for quote in quotes if quote.strip()]
    if not patterns:
        return [Piece(text, False)]
    # Yakalama grubuyla bölünen metinde eşleşmeler tek sıralara düşer.
    parts = re.split(f"({'|'.join(patterns)})", text, flags=re.IGNORECASE)
    return [Piece(part, index % 2 == 1) for index, part in enumerate(parts) if part]


def _row(source: Source, marked: bool) -> Row:
    assert source.sheet_row is not None
    cells = [cell.partition(": ") for cell in source.text.split(" | ")]
    names, values = tuple(cell[0] for cell in cells), tuple(cell[2] for cell in cells)
    return Row(source.sheet_row, names, values, marked)
