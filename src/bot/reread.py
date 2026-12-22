"""Tam okunamamış belgeleri saklanan dosyalarından yeniden okur; yeniden yükleme gerekmez."""

import os

import psycopg

from bot.embedding import BgeM3
from bot.ingest import read_again
from bot.reading import TextLayerReader


def main() -> None:
    embed = BgeM3()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as db:
        waiting = db.execute(
            "SELECT id, title FROM documents WHERE unread <> '{}' ORDER BY id"
        ).fetchall()
        for document_id, title in waiting:
            try:
                added = read_again(db, document_id, TextLayerReader(), embed)
            except ValueError as error:
                print(f"{title}: değişmedi. {error}")
                continue
            print(f"{title}: {added.chunks} parça")
            for warning in added.warnings:
                print(f"  {warning}")


if __name__ == "__main__":
    main()
