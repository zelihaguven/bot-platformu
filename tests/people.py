"""Paylaşma ve marketplace testlerinin ortak kişileri, botları ve belgeleri."""

from dataclasses import dataclass
from pathlib import Path

import psycopg
from test_ingest import LONG, fake_embed, make_pdf

from bot.building import BotText, create_bot
from bot.ingest import add_document
from bot.reading import TextLayerReader

TEXT = BotText("Dikim botu", "Kısa yaz.", [("paça", "leg")], "leaf")


@dataclass(frozen=True)
class People:
    """Ayşe'nin botunda kendi belgesi, Can'ın departmana açık belgesi ve şirket belgesi var."""

    ayse: int
    bora: int
    can: int
    admin: int
    bot: int
    own: int
    of_can: int
    of_company: int


def make_people(db: psycopg.Connection, folder: Path) -> People:
    ayse, bora, can, admin = (
        row_id(
            db,
            "INSERT INTO users (name, department, is_admin) VALUES (%s, %s, %s) RETURNING id",
            *row,
        )
        for row in (
            ("Ayşe", "Dikim", False),
            ("Bora", "Satış", False),
            ("Can", "Dikim", False),
            ("Yönetici", None, True),
        )
    )
    bot = create_bot(db, ayse, TEXT)
    own = upload(db, folder, "Ayşe", ayse, bot)
    of_can = upload(db, folder, "Can", can, None, "department", "Dikim")
    company_bot = create_bot(db, admin, TEXT, company=True)
    of_company = upload(db, folder, "Şirket", admin, company_bot, "company")
    db.execute(
        "INSERT INTO bot_documents VALUES (%s, %s), (%s, %s)", (bot, of_can, bot, of_company)
    )
    return People(ayse, bora, can, admin, bot, own, of_can, of_company)


def row_id(db: psycopg.Connection, query: str, *values: object) -> int:
    row = db.execute(query.encode(), values).fetchone()
    assert row is not None
    return int(row[0])


def upload(
    db: psycopg.Connection,
    folder: Path,
    name: str,
    user: int,
    bot: int | None,
    visibility: str = "private",
    department: str | None = None,
    text: str = LONG,
) -> int:
    path = make_pdf(folder / f"{name}.pdf", [[text] * 4])
    return add_document(
        db,
        path,
        user,
        TextLayerReader(),
        fake_embed,
        bot_id=bot,
        visibility=visibility,
        department=department,
    ).document_id
