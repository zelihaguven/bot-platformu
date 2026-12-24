"""Cevabın dayandığı belge parçasının sağda açılan görünümü."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg.rows import class_row

from bot.answering import Source
from bot.drawing import PAGE_KINDS, Area, open_page
from bot.xhtml import SHEET_KINDS

_AROUND = 50
"""Excel sayfası ya da Word bölümü çok uzun olabilir; dayanılan parçanın yalnız çevresi açılır."""
_PAGE_FILES = [f"%{kind}" for kind in PAGE_KINDS]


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
    number: int | None
    """Yalnız eski Excel'de bilinir."""
    names: tuple[str, ...]
    values: tuple[str, ...]
    marked: bool


@dataclass(frozen=True)
class Picture:
    width: float
    height: float
    marks: list[Area]


@dataclass(frozen=True)
class Part:
    """Belgenin tek sayfası, bölümü ya da Excel sayfası."""

    title: str
    place: str
    page: int | None
    section: str
    passages: list[Passage]
    rows: list[Row]
    previous: int | None
    next: int | None
    """Komşu yerlerden birer parça; ikisi de `read_part`a verilebilir."""
    picture: Picture | None
    """PDF sayfasıysa dolu; resmin kendisi `chunk` ile `read_page_image`dan istenir."""
    chunk: int
    cited: int
    quotes: Sequence[str]
    """Cevabın dayandığı parça ve alıntılar; komşu yere geçip dönünce işaret kaybolmasın diye."""


def read_part(
    db: psycopg.Connection,
    user_id: int,
    bot_id: int,
    chunk_id: int,
    quotes: Sequence[str],
    cited: int | None = None,
) -> Part:
    """Parçanın durduğu yerin tamamı. Alıntılar, dayanılan parça (`cited`) buradaysa işaretlenir."""
    cited = cited or chunk_id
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
                 AND (t.page IS NOT NULL OR abs(c.id - t.id) <= %(around)s)
               ORDER BY c.id""",
            {"chunk": chunk_id, "user": user_id, "bot": bot_id, "around": _AROUND},
        ).fetchall()
    if not sources:
        raise PermissionError("Bu belge yok ya da sana açık değil")
    here = next(source for source in sources if source.chunk_id == chunk_id)
    previous, following = _neighbours(db, here)
    in_sheet = _is_sheet(db, here.document_id)
    shown = quotes if any(source.chunk_id == cited for source in sources) else []
    return Part(
        here.title,
        here.section if in_sheet else here.place,
        here.page,
        here.section,
        [] if in_sheet else _passages(sources, shown),
        [_row(source, source.chunk_id == cited and bool(shown)) for source in sources]
        if in_sheet
        else [],
        previous,
        following,
        _picture(db, here, cited, shown),
        chunk_id,
        cited,
        quotes,
    )


def read_page_image(db: psycopg.Connection, user_id: int, bot_id: int, chunk_id: int) -> bytes:
    """Parçanın durduğu PDF sayfasının resmi; kişiye bu botta açık olmayan belgeninki verilmez."""
    row = db.execute(
        """SELECT f.content, c.page
           FROM chunks c JOIN document_files f USING (document_id)
           WHERE c.id = %(chunk)s AND c.page IS NOT NULL AND lower(f.name) LIKE ANY(%(kinds)s)
             AND document_id IN (SELECT searchable_documents(%(user)s, %(bot)s))""",
        {"chunk": chunk_id, "user": user_id, "bot": bot_id, "kinds": _PAGE_FILES},
    ).fetchone()
    if row is None:
        raise PermissionError("Bu sayfanın resmi yok ya da sana açık değil")
    with open_page(row[0], row[1]) as page:
        return page.image()


def _picture(
    db: psycopg.Connection, here: Source, cited: int, quotes: Sequence[str]
) -> Picture | None:
    """Alıntı metin katmanındaysa cümlenin, yalnız resimdeyse dayanılan tablo satırının
    yeri işaretlenir."""
    row = db.execute(
        "SELECT f.content, c.band FROM document_files f JOIN chunks c USING (document_id) "
        "WHERE document_id = %s AND c.id = %s AND lower(f.name) LIKE ANY(%s)",
        (here.document_id, cited, _PAGE_FILES),
    ).fetchone()
    if row is None or here.page is None:
        return None
    with open_page(row[0], here.page) as page:
        marks = [area for quote in quotes for area in page.find(quote)]
        if quotes and not marks and row[1]:
            top, bottom = row[1]
            marks = [Area(0, top, 1, bottom - top)]
        return Picture(*page.size(), marks)


def _is_sheet(db: psycopg.Connection, document_id: int) -> bool:
    row = db.execute(
        "SELECT name FROM document_files WHERE document_id = %s", (document_id,)
    ).fetchone()
    return row is not None and Path(row[0]).suffix.lower() in SHEET_KINDS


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
    # Ara hücreleri atlayan alıntının hücreleri, yalnız geldiği satırda ayrı ayrı işaretlenir.
    row = [quote for quote in quotes if any(_quotes_row(quote, line) for line in text.splitlines())]
    marked = [*quotes, *(cell for quote in row for cell in quote.split(" | "))]
    patterns = [r"\s+".join(map(re.escape, quote.split())) for quote in marked if quote.strip()]
    if not patterns:
        return [Piece(text, False)]
    # Yakalama grubuyla bölünen metinde eşleşmeler tek sıralara düşer.
    parts = re.split(f"({'|'.join(patterns)})", text, flags=re.IGNORECASE)
    return [Piece(part, index % 2 == 1) for index, part in enumerate(parts) if part]


def _quotes_row(quote: str, line: str) -> bool:
    """Alıntı aradaki hücreleri atlayıp satırın bütün hücrelerini sırayla sayıyor: "Ebat: Bel |
    S: 38 | M: 40" satırından "Ebat: Bel | M: 40"."""
    cells = iter([" ".join(cell.split()).casefold() for cell in line.split("|")])
    parts = [" ".join(part.split()).casefold() for part in quote.split("|")]
    # `in` yineleyiciyi ilerletir: parçalar aynı sırayla aranır.
    return len(parts) > 1 and all(part and part in cells for part in parts)


def _row(source: Source, marked: bool) -> Row:
    cells = [cell.partition(": ") for cell in source.text.split(" | ")]
    names, values = tuple(cell[0] for cell in cells), tuple(cell[2] for cell in cells)
    return Row(source.sheet_row, names, values, marked)
