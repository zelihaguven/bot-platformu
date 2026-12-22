"""Belgeyi okur, parçalar, vektörünü çıkarır ve kütüphaneye yazar."""

import argparse
import os
from dataclasses import dataclass
from pathlib import Path

import psycopg

from bot.chunking import build_chunks
from bot.document import DocumentMeta
from bot.embedding import BgeM3, Embed
from bot.reading import PageReader, TextLayerReader, read_pdf
from bot.text import guess_language


@dataclass(frozen=True)
class Added:
    document_id: int
    chunks: int
    incomplete_pages: list[int]


def add_document(
    db: psycopg.Connection,
    path: Path,
    owner_id: int,
    reader: PageReader,
    embed: Embed,
    *,
    bot_id: int | None = None,
    visibility: str = "private",
    department: str | None = None,
) -> Added:
    """Belge ya bütün parçalarıyla yazılır ya hiç yazılmaz. `bot_id` verilirse o bota bağlanır."""
    if path.suffix.lower() != ".pdf":
        raise ValueError(f"Şimdilik yalnız PDF yüklenebilir: {path.name}")
    pages = list(read_pdf(path, reader))
    elements = [element for page in pages for element in page.elements]
    chunks = build_chunks(elements, DocumentMeta(doc_id=path.stem, title=path.stem))
    if not chunks:
        raise ValueError(f"Belgede okunabilir metin yok, sayfalar resim olabilir: {path.name}")
    language = guess_language(chunk.text for chunk in chunks)
    vectors = embed([chunk.embed_text for chunk in chunks])

    with db.transaction(), db.cursor() as cursor:
        row = cursor.execute(
            "INSERT INTO documents (owner_id, title, visibility, department, language) "
            "VALUES (%s, %s, %s, %s, %s::regconfig) RETURNING id",
            (owner_id, path.stem, visibility, department, language),
        ).fetchone()
        assert row is not None
        document_id: int = row[0]
        cursor.executemany(
            "INSERT INTO chunks (document_id, page, content, embedding, terms) "
            "VALUES (%s, %s, %s, %s, search_terms(%s::regconfig, %s))",
            [
                (
                    document_id,
                    chunk.location.page,
                    chunk.text,
                    str(vector),
                    language,
                    chunk.embed_text,
                )
                for chunk, vector in zip(chunks, vectors, strict=True)
            ],
        )
        if bot_id is not None:
            linked = cursor.execute(
                "INSERT INTO bot_documents SELECT id, %s FROM bots WHERE id = %s AND owner_id = %s",
                (document_id, bot_id, owner_id),
            )
            if linked.rowcount == 0:
                raise PermissionError("Belge yalnız kendi botuna eklenebilir")
    return Added(document_id, len(chunks), [page.number for page in pages if not page.complete])


def main() -> None:
    parser = argparse.ArgumentParser(description="PDF belgelerini kütüphaneye yükler")
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--owner", type=int, required=True, help="belgenin sahibi (users.id)")
    parser.add_argument("--bot", type=int, help="belgenin bağlanacağı bot (bots.id)")
    parser.add_argument(
        "--visibility", choices=["private", "department", "company"], default="private"
    )
    parser.add_argument("--department")
    options = parser.parse_args()

    embed = BgeM3()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as db:
        for path in options.files:
            try:
                added = add_document(
                    db,
                    path,
                    options.owner,
                    TextLayerReader(),
                    embed,
                    bot_id=options.bot,
                    visibility=options.visibility,
                    department=options.department,
                )
            except ValueError as error:
                print(f"{path.name}: yüklenmedi. {error}")
                continue
            print(f"{path.name}: belge {added.document_id}, {added.chunks} parça")
            if added.incomplete_pages:
                pages = ", ".join(map(str, added.incomplete_pages))
                print(f"  Resim olabilir, tam okunamadı: sayfa {pages}")


if __name__ == "__main__":
    main()
