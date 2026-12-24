"""Ekranı denemek için uydurma kullanıcı, bot ve belgeleri boş veritabanına yükler."""

import os
from pathlib import Path

import psycopg

from bot.building import BotText, create_bot
from bot.embedding import Embed, embedder
from bot.ingest import add_document
from bot.tika import LocalTika, Tika
from bot.vision import Eyes

_EXAMPLES = Path(__file__).parents[2] / "examples"
# Adı, departmanı ve yönetici olup olmadığı.
_USERS = (("Deneme 1", "Dikim", False), ("Deneme 2", "Satış", False), ("Yönetici", "Dikim", True))
_SHORT = "Kısa ve açık yaz."
# Şirket botlarının adı, ikonu, ne işe yaradığı, talimatı, açık olduğu departman (boşsa herkes)
# ve belgeleri.
# Belgenin izni de botunkidir.
_BOTS: tuple[tuple[str, str, str, str, str | None, tuple[str, ...]], ...] = (
    (
        "Dikim botu",
        "drop",
        "Dikiş ayarları, kalite kontrol ve ölçü tabloları",
        _SHORT,
        None,
        ("Dikim el kitabı.pdf", "Kalite talimatı.docx", "Ölçü tablosu.xlsx"),
    ),
    (
        "Taranmış föy botu",
        "arch",
        "Taranmış föydeki ölçüler",
        _SHORT,
        "Dikim",
        ("Taranmış föy.pdf",),
    ),
    (
        "Yazım yardımcısı",
        "clover",
        "Metinleri düzeltir ve kısaltır",
        "Metinleri düzeltmeye yardım et.",
        None,
        (),
    ),
)


def load(db: psycopg.Connection, tika: Tika, embed: Embed) -> None:
    if db.execute("SELECT FROM users LIMIT 1").fetchone() is not None:
        raise ValueError("Veritabanında kullanıcı var; örnekler yalnız boş veritabanına yüklenir.")
    with db.transaction():
        for user in _USERS:
            db.execute("INSERT INTO users (name, department, is_admin) VALUES (%s, %s, %s)", user)
        (admin_id,) = db.execute("SELECT id FROM users WHERE is_admin").fetchone() or (0,)
        for bot, icon, description, instructions, bot_department, files in _BOTS:
            text = BotText(bot, instructions, [], icon, description)
            bot_id = create_bot(db, admin_id, text, company=True, department=bot_department)
            for file in files:
                add_document(
                    db,
                    _EXAMPLES / file,
                    admin_id,
                    tika,
                    embed,
                    bot_id=bot_id,
                    visibility="department" if bot_department else "company",
                    department=bot_department,
                )


def main() -> None:
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as db:
        try:
            load(db, LocalTika(Eyes(None)), embedder())
        except ValueError as error:
            raise SystemExit(str(error)) from error
    print("Örnek kullanıcılar, botlar ve belgeler yüklendi.")


if __name__ == "__main__":
    main()
