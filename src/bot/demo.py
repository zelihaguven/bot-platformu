"""Ekranı denemek için uydurma kullanıcı, bot ve belgeleri boş veritabanına yükler."""

import os
from pathlib import Path

import psycopg

from bot.embedding import BgeM3, Embed
from bot.ingest import add_document
from bot.reading import TextLayerReader

_EXAMPLES = Path(__file__).parents[2] / "examples"
_USERS = (("Deneme 1", "Dikim"), ("Deneme 2", "Satış"))
_SHORT = "Kısa ve açık yaz."
# Bot adı, ikonu, talimatı, açık olduğu departman (boşsa herkes) ve belgeleri.
# Belgenin izni de botunkidir.
_BOTS: tuple[tuple[str, str, str, str | None, tuple[str, ...]], ...] = (
    (
        "Dikim botu",
        "drop",
        _SHORT,
        None,
        ("Dikim el kitabı.pdf", "Kalite talimatı.docx", "Ölçü tablosu.xlsx"),
    ),
    ("Taranmış föy botu", "arch", _SHORT, "Dikim", ("Taranmış föy.pdf",)),
    ("Yazım yardımcısı", "clover", "Metinleri düzeltmeye yardım et.", None, ()),
)


def load(db: psycopg.Connection, embed: Embed) -> None:
    if db.execute("SELECT FROM users LIMIT 1").fetchone() is not None:
        raise ValueError("Veritabanında kullanıcı var; örnekler yalnız boş veritabanına yüklenir.")
    with db.transaction():
        for name, department in _USERS:
            db.execute("INSERT INTO users (name, department) VALUES (%s, %s)", (name, department))
        (owner_id,) = db.execute("SELECT min(id) FROM users").fetchone() or (0,)
        for bot, icon, instructions, bot_department, files in _BOTS:
            visibility = "department" if bot_department else "company"
            (bot_id,) = db.execute(
                "INSERT INTO bots (owner_id, name, icon, instructions, visibility, department) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (owner_id, bot, icon, instructions, visibility, bot_department),
            ).fetchone() or (0,)
            for file in files:
                add_document(
                    db,
                    _EXAMPLES / file,
                    owner_id,
                    TextLayerReader(),
                    embed,
                    bot_id=bot_id,
                    visibility=visibility,
                    department=bot_department,
                )


def main() -> None:
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as db:
        try:
            load(db, BgeM3())
        except ValueError as error:
            raise SystemExit(str(error)) from error
    print("Örnek kullanıcılar, botlar ve belgeler yüklendi.")


if __name__ == "__main__":
    main()
