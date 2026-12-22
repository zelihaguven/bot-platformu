"""Bot kurma ve düzenleme. Kişinin botunu kendisi, şirket botunu yönetici değiştirir."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.rows import class_row

GlossaryTerm = tuple[str, str]
"""Terim ve belgelerdeki karşılığı."""

ICONS = {
    "drop": "Damla",
    "pebble": "Çakıl",
    "leaf": "Yaprak",
    "arch": "Kemer",
    "cloud": "Bulut",
    "diamond": "Elmas",
    "clover": "Yonca",
    "hill": "Tepe",
}
"""Saklanan ad ve ekran okuyucunun söylediği adı. Çizimler: web/templates/icons.html."""


@dataclass(frozen=True)
class BotText:
    name: str
    instructions: str
    glossary: Sequence[GlossaryTerm]
    """Yalnız bu botta geçen terimler; ortak sözlük ayrıca her botta geçer."""
    icon: str
    description: str = ""
    """Ne işe yaradığı, bir cümle; marketplace'te görünür."""

    def __post_init__(self) -> None:
        if not self.name.strip() or not self.instructions.strip():
            raise ValueError("Ad ve talimat boş olamaz.")
        if self.icon not in ICONS:
            raise ValueError("Bu ikon listede yok.")


@dataclass(frozen=True)
class OldInstructions:
    id: int
    instructions: str
    replaced_at: datetime


@dataclass(frozen=True)
class BotDocument:
    id: int
    title: str
    visibility: str
    department: str | None
    readable: bool
    unread: list[str]
    owned: bool
    """Kişinin kendi belgesi; başkalarına kapatabilir."""
    managed: bool
    """Silebilir: kendi belgesi ya da yöneticiyse şirketin belgesi."""
    shared_with: int
    """Paylaşımla izin alan kişi sayısı; yalnız sahibine söylenir, başkasında 0."""
    bots: int
    """Bağlı olduğu bot sayısı, kopyalar da içinde: silinince hepsinden çıkar. Silemeyene 0."""


def create_bot(
    db: psycopg.Connection,
    user_id: int,
    text: BotText,
    *,
    company: bool = False,
    department: str | None = None,
) -> int:
    """Kişinin kendi botu ya da, yöneticiyse, şirket botu. `department` şirket botunu daraltır."""
    owner_id = None if company else user_id
    with db.transaction():
        allowed = db.execute("SELECT WHERE manages(%s, %s)", (user_id, owner_id))
        if allowed.rowcount == 0:
            raise PermissionError("Şirket botunu yalnız yönetici kurabilir")
        row = db.execute(
            "INSERT INTO bots (owner_id, department, name, instructions, icon, description) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (
                owner_id,
                department,
                text.name.strip(),
                text.instructions.strip(),
                text.icon,
                text.description.strip(),
            ),
        ).fetchone()
        assert row is not None
        bot_id: int = row[0]
        _write_glossary(db, bot_id, text.glossary)
    return bot_id


def read_bot(db: psycopg.Connection, user_id: int, bot_id: int) -> BotText:
    row = db.execute(
        "SELECT name, instructions, icon, description FROM bots "
        "WHERE id = %s AND manages(%s, owner_id)",
        (bot_id, user_id),
    ).fetchone()
    if row is None:
        raise PermissionError("Bu botu yalnız sahibi, şirket botunu yönetici düzenleyebilir")
    glossary = db.execute(
        "SELECT term, equivalent FROM glossary_terms WHERE bot_id = %s ORDER BY term, equivalent",
        (bot_id,),
    ).fetchall()
    name, instructions, icon, description = row
    return BotText(name, instructions, glossary, icon, description)


def save_bot(db: psycopg.Connection, user_id: int, bot_id: int, text: BotText) -> None:
    with db.transaction():
        read_bot(db, user_id, bot_id)
        instructions = text.instructions.strip()
        # Tarayıcı satır sonunu \r\n yollar; yalnız bu fark değişiklik sayılmaz.
        db.execute(
            "INSERT INTO old_instructions (bot_id, instructions) SELECT id, instructions FROM bots "
            r"WHERE id = %s AND replace(instructions, E'\r\n', E'\n') <> %s",
            (bot_id, instructions.replace("\r\n", "\n")),
        )
        db.execute(
            "UPDATE bots SET name = %s, instructions = %s, icon = %s, description = %s "
            "WHERE id = %s",
            (
                text.name.strip(),
                instructions,
                text.icon,
                text.description.strip(),
                bot_id,
            ),
        )
        db.execute("DELETE FROM glossary_terms WHERE bot_id = %s", (bot_id,))
        _write_glossary(db, bot_id, text.glossary)


def old_instructions(db: psycopg.Connection, user_id: int, bot_id: int) -> list[OldInstructions]:
    """Talimatın önceki halleri, en son değiştirilen başta."""
    with db.cursor(row_factory=class_row(OldInstructions)) as cursor:
        return cursor.execute(
            "SELECT o.id, o.instructions, o.replaced_at "
            "FROM old_instructions o JOIN bots b ON b.id = o.bot_id "
            "WHERE b.id = %s AND manages(%s, b.owner_id) ORDER BY o.id DESC",
            (bot_id, user_id),
        ).fetchall()


def parse_glossary(text: str) -> list[GlossaryTerm]:
    """Her satır "terim = karşılık"; boş satır atlanır."""
    terms: dict[GlossaryTerm, None] = {}
    for line in filter(str.strip, text.splitlines()):
        term, _, equivalent = (part.strip() for part in line.partition("="))
        if not term or not equivalent:
            raise ValueError(f"Sözlük satırı “terim = karşılık” biçiminde olmalı: {line.strip()}")
        terms[term, equivalent] = None
    return list(terms)


def bot_documents(db: psycopg.Connection, user_id: int, bot_id: int) -> list[BotDocument]:
    """Bottaki belgelerden kişinin görebildikleri."""
    with db.cursor(row_factory=class_row(BotDocument)) as cursor:
        return cursor.execute(
            "SELECT id, title, visibility, department, unread, "
            "EXISTS (SELECT FROM chunks WHERE document_id = documents.id) AS readable, "
            "owner_id IS NOT DISTINCT FROM %(user)s AS owned, "
            "manages(%(user)s, owner_id) AS managed, "
            "(SELECT count(*) FROM document_permissions "
            "WHERE document_id = documents.id AND owner_id = %(user)s) AS shared_with, "
            "(SELECT count(*) FROM bot_documents "
            "WHERE document_id = documents.id AND manages(%(user)s, owner_id)) AS bots "
            "FROM documents WHERE id IN (SELECT searchable_documents(%(user)s, %(bot)s)) "
            "ORDER BY title, id",
            {"user": user_id, "bot": bot_id},
        ).fetchall()


def addable_documents(db: psycopg.Connection, user_id: int, bot_id: int) -> list[tuple[int, str]]:
    """Kütüphanede kişinin görebildiği ama botta olmayan belgeler."""
    return db.execute(
        "SELECT id, title FROM documents WHERE id IN (SELECT visible_documents(%s)) "
        "AND id NOT IN (SELECT document_id FROM bot_documents WHERE bot_id = %s) "
        "ORDER BY title, id",
        (user_id, bot_id),
    ).fetchall()


def attach_document(db: psycopg.Connection, user_id: int, bot_id: int, document_id: int) -> None:
    read_bot(db, user_id, bot_id)
    db.execute(
        "INSERT INTO bot_documents SELECT %s, id FROM documents "
        "WHERE id = %s AND id IN (SELECT visible_documents(%s)) ON CONFLICT DO NOTHING",
        (bot_id, document_id, user_id),
    )


def detach_document(db: psycopg.Connection, user_id: int, bot_id: int, document_id: int) -> None:
    """Belge kütüphanede kalır, yalnız bu bottan çıkar."""
    read_bot(db, user_id, bot_id)
    db.execute(
        "DELETE FROM bot_documents WHERE bot_id = %s AND document_id = %s", (bot_id, document_id)
    )


def _write_glossary(db: psycopg.Connection, bot_id: int, terms: Sequence[GlossaryTerm]) -> None:
    with db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO glossary_terms VALUES (%s, %s, %s)", [(bot_id, *term) for term in terms]
        )
