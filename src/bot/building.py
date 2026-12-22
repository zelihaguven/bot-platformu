"""Bot kurma ve düzenleme. Yalnız botun sahibi değiştirebilir."""

from collections.abc import Sequence
from dataclasses import dataclass

import psycopg
from psycopg.rows import class_row

GlossaryTerm = tuple[str, str]
"""Terim ve belgelerdeki karşılığı."""

ICONS = {
    "": "Varsayılan",
    "scissors": "Makas",
    "ruler": "Cetvel",
    "check": "Onay",
    "shirt": "Giysi",
    "pencil": "Kalem",
    "box": "Kutu",
    "truck": "Kamyon",
    "tool": "Alet",
    "people": "Kişiler",
    "calendar": "Takvim",
    "computer": "Bilgisayar",
    "book": "Kitap",
}
"""Saklanan ad ve formda görünen adı. Çizimi ekran seçer."""


@dataclass(frozen=True)
class BotText:
    name: str
    instructions: str
    glossary: Sequence[GlossaryTerm]
    """Yalnız bu botta geçen terimler; ortak sözlük ayrıca her botta geçer."""
    icon: str = ""

    def __post_init__(self) -> None:
        if not self.name.strip() or not self.instructions.strip():
            raise ValueError("Ad ve talimat boş olamaz.")
        if self.icon not in ICONS:
            raise ValueError("Bu ikon listede yok.")


@dataclass(frozen=True)
class BotDocument:
    id: int
    title: str
    visibility: str
    department: str | None
    readable: bool
    unread: list[str]


def create_bot(db: psycopg.Connection, owner_id: int, text: BotText) -> int:
    """Bot yalnız sahibine açık kurulur."""
    with db.transaction():
        row = db.execute(
            "INSERT INTO bots (owner_id, name, instructions, icon) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            (owner_id, text.name.strip(), text.instructions.strip(), text.icon),
        ).fetchone()
        assert row is not None
        bot_id: int = row[0]
        _write_glossary(db, bot_id, text.glossary)
    return bot_id


def read_bot(db: psycopg.Connection, owner_id: int, bot_id: int) -> BotText:
    row = db.execute(
        "SELECT name, instructions, icon FROM bots WHERE id = %s AND owner_id = %s",
        (bot_id, owner_id),
    ).fetchone()
    if row is None:
        raise PermissionError("Bu botu yalnız sahibi düzenleyebilir")
    glossary = db.execute(
        "SELECT term, equivalent FROM glossary_terms WHERE bot_id = %s ORDER BY term, equivalent",
        (bot_id,),
    ).fetchall()
    name, instructions, icon = row
    return BotText(name, instructions, glossary, icon)


def save_bot(db: psycopg.Connection, owner_id: int, bot_id: int, text: BotText) -> None:
    with db.transaction():
        read_bot(db, owner_id, bot_id)
        db.execute(
            "UPDATE bots SET name = %s, instructions = %s, icon = %s WHERE id = %s",
            (text.name.strip(), text.instructions.strip(), text.icon, bot_id),
        )
        db.execute("DELETE FROM glossary_terms WHERE bot_id = %s", (bot_id,))
        _write_glossary(db, bot_id, text.glossary)


def parse_glossary(text: str) -> list[GlossaryTerm]:
    """Her satır "terim = karşılık"; boş satır atlanır."""
    terms: dict[GlossaryTerm, None] = {}
    for line in filter(str.strip, text.splitlines()):
        term, _, equivalent = (part.strip() for part in line.partition("="))
        if not term or not equivalent:
            raise ValueError(f"Sözlük satırı “terim = karşılık” biçiminde olmalı: {line.strip()}")
        terms[term, equivalent] = None
    return list(terms)


def bot_documents(db: psycopg.Connection, owner_id: int, bot_id: int) -> list[BotDocument]:
    """Bottaki belgelerden sahibinin görebildikleri."""
    with db.cursor(row_factory=class_row(BotDocument)) as cursor:
        return cursor.execute(
            "SELECT id, title, visibility, department, unread, "
            "EXISTS (SELECT FROM chunks WHERE document_id = documents.id) AS readable "
            "FROM documents WHERE id IN (SELECT searchable_documents(%s, %s)) ORDER BY title, id",
            (owner_id, bot_id),
        ).fetchall()


def addable_documents(db: psycopg.Connection, owner_id: int, bot_id: int) -> list[tuple[int, str]]:
    """Kütüphanede kişinin görebildiği ama botta olmayan belgeler."""
    return db.execute(
        "SELECT id, title FROM documents WHERE id IN (SELECT visible_documents(%s)) "
        "AND id NOT IN (SELECT document_id FROM bot_documents WHERE bot_id = %s) "
        "ORDER BY title, id",
        (owner_id, bot_id),
    ).fetchall()


def attach_document(db: psycopg.Connection, owner_id: int, bot_id: int, document_id: int) -> None:
    read_bot(db, owner_id, bot_id)
    db.execute(
        "INSERT INTO bot_documents SELECT %s, id FROM documents "
        "WHERE id = %s AND id IN (SELECT visible_documents(%s)) ON CONFLICT DO NOTHING",
        (bot_id, document_id, owner_id),
    )


def detach_document(db: psycopg.Connection, owner_id: int, bot_id: int, document_id: int) -> None:
    """Belge kütüphanede kalır, yalnız bu bottan çıkar."""
    read_bot(db, owner_id, bot_id)
    db.execute(
        "DELETE FROM bot_documents WHERE bot_id = %s AND document_id = %s", (bot_id, document_id)
    )


def _write_glossary(db: psycopg.Connection, bot_id: int, terms: Sequence[GlossaryTerm]) -> None:
    with db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO glossary_terms VALUES (%s, %s, %s)", [(bot_id, *term) for term in terms]
        )
