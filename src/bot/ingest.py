"""Belgeyi okur, parçalar, vektörünü çıkarır ve kütüphaneye yazar."""

import argparse
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg

from bot.chunking import build_chunks
from bot.document import Chunk, DocumentMeta
from bot.embedding import Embed, Vector, embedder
from bot.model import ModelUnavailable
from bot.reading import read_file
from bot.text import guess_language
from bot.tika import Tika, tika_server
from bot.vision import page_model


@dataclass(frozen=True)
class Added:
    document_id: int
    chunks: int
    warnings: list[str]
    """Okunamayan yerler; yükleyene gösterilir."""


@dataclass(frozen=True)
class _Content:
    chunks: list[Chunk]
    vectors: Sequence[Vector | None]
    language: str
    warnings: list[str]


def add_document(
    db: psycopg.Connection,
    path: Path,
    user_id: int,
    tika: Tika,
    embed: Embed,
    *,
    bot_id: int | None = None,
    visibility: str = "private",
    department: str | None = None,
) -> Added:
    """Belge ya bütün parçalarıyla yazılır ya hiç yazılmaz. `bot_id` verilirse o bota bağlanır
    ve botun sahibinin olur: şirket botuna yüklenen belge şirketindir. Sahibinin o botta aynı adlı
    dosyası varsa yenisi onun yerine geçer, öbür botlarda da.
    Hiç metni okunamayan belge de saklanır; okuyucu değişince dosyanın aslından okunur."""
    content = _prepare(path, tika, embed)

    with db.transaction(), db.cursor() as cursor:
        owner_id: int | None = user_id
        document_id = None
        if bot_id is not None:
            owner_id = _lock_bot(cursor, bot_id, user_id)
            if owner_id is None and visibility == "private":
                raise ValueError("Şirket botunun belgesi yalnız bir kişiye açık olamaz.")
            document_id = _same_file(cursor, bot_id, owner_id, path.name)
        if document_id is None:
            document_id = _new_document(cursor, owner_id, path.stem, visibility, department)
            if bot_id is not None:
                cursor.execute("INSERT INTO bot_documents VALUES (%s, %s)", (bot_id, document_id))
        cursor.execute(
            "UPDATE documents SET visibility = %s, department = %s WHERE id = %s",
            (visibility, department, document_id),
        )
        cursor.execute(
            "INSERT INTO document_files VALUES (%s, %s, %s) "
            "ON CONFLICT (document_id) DO UPDATE SET content = excluded.content",
            (document_id, path.name, path.read_bytes()),
        )
        _write_content(cursor, document_id, path.name, content)
    return Added(document_id, len(content.chunks), content.warnings)


def _lock_bot(cursor: psycopg.Cursor, bot_id: int, user_id: int) -> int | None:
    """Botun sahibi; şirket botunda None. Aynı dosya aynı anda iki kez yüklenirse ikincisi
    birincisini görsün diye bot kilitlenir."""
    row = cursor.execute(
        "SELECT owner_id FROM bots WHERE id = %s AND manages(%s, owner_id) FOR UPDATE",
        (bot_id, user_id),
    ).fetchone()
    if row is None:
        raise PermissionError("Belge kendi botuna, yöneticiysen şirket botuna eklenebilir")
    owner_id: int | None = row[0]
    return owner_id


def _same_file(cursor: psycopg.Cursor, bot_id: int, owner_id: int | None, name: str) -> int | None:
    row = cursor.execute(
        "SELECT max(id) FROM documents WHERE owner_id IS NOT DISTINCT FROM %s "
        "AND id IN (SELECT document_id FROM bot_documents WHERE bot_id = %s) "
        "AND id IN (SELECT document_id FROM document_files WHERE name = %s)",
        (owner_id, bot_id, name),
    ).fetchone()
    return row[0] if row else None


def _new_document(
    cursor: psycopg.Cursor,
    owner_id: int | None,
    title: str,
    visibility: str,
    department: str | None,
) -> int:
    row = cursor.execute(
        "INSERT INTO documents (owner_id, title, visibility, department) "
        "VALUES (%s, %s, %s, %s) RETURNING id",
        (owner_id, title, visibility, department),
    ).fetchone()
    assert row is not None
    document_id: int = row[0]
    return document_id


def read_again(
    db: psycopg.Connection,
    document_id: int,
    tika: Tika,
    embed: Embed,
) -> Added:
    """Belgeyi saklanan dosyasından yeniden okur; parçaları ya bütünüyle değişir ya hiç."""
    row = db.execute(
        "SELECT name, content FROM document_files WHERE document_id = %s", (document_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"Belgenin saklanan dosyası yok: {document_id}")
    name, file = row
    with TemporaryDirectory() as folder:
        path = Path(folder, name)
        path.write_bytes(file)
        content = _prepare(path, tika, embed)

    with db.transaction(), db.cursor() as cursor:
        _write_content(cursor, document_id, name, content)
    return Added(document_id, len(content.chunks), content.warnings)


def _prepare(path: Path, tika: Tika, embed: Embed) -> _Content:
    elements, warnings = read_file(path, tika)
    chunks = build_chunks(elements, DocumentMeta(doc_id=path.stem, title=path.stem))
    if not chunks and not warnings:
        raise ValueError(f"Belge boş: {path.name}")
    vectors = embed([chunk.embed_text for chunk in chunks], "search_document")
    language = guess_language(chunk.text for chunk in chunks)
    return _Content(chunks, vectors, language, warnings)


def _write_content(cursor: psycopg.Cursor, document_id: int, name: str, content: _Content) -> None:
    """Eski parçaların yerine yenilerini yazar. Okunmuş belge, boş çıkan okumayla silinmez."""
    deleted = cursor.execute("DELETE FROM chunks WHERE document_id = %s", (document_id,))
    if deleted.rowcount and not content.chunks:
        raise ValueError(f"Yeni okuma boş çıktı, eskisi korundu: {name}")
    cursor.execute(
        "UPDATE documents SET language = %s::regconfig, unread = %s WHERE id = %s",
        (content.language, content.warnings, document_id),
    )
    cursor.executemany(
        "INSERT INTO chunks (document_id, page, band, section, sheet_row, content, "
        "numbers_unconfirmed, embedding, terms) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, search_terms(%s::regconfig, %s))",
        [
            (
                document_id,
                chunk.location.page,
                chunk.location.band and list(chunk.location.band),
                chunk.section,
                chunk.location.row,
                chunk.text,
                chunk.numbers_unconfirmed,
                vector and str(vector),
                content.language,
                chunk.embed_text,
            )
            for chunk, vector in zip(content.chunks, content.vectors, strict=True)
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Belgeleri kütüphaneye yükler")
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--owner", type=int, required=True, help="yükleyen kişi (users.id)")
    parser.add_argument("--bot", type=int, help="belgenin bağlanacağı bot (bots.id)")
    parser.add_argument(
        "--visibility", choices=["private", "department", "company"], default="private"
    )
    parser.add_argument("--department")
    options = parser.parse_args()

    embed = embedder()
    tika = tika_server(page_model())
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as db:
        for path in options.files:
            try:
                added = add_document(
                    db,
                    path,
                    options.owner,
                    tika,
                    embed,
                    bot_id=options.bot,
                    visibility=options.visibility,
                    department=options.department,
                )
            except (ValueError, ModelUnavailable) as error:
                print(f"{path.name}: yüklenmedi. {error}")
                continue
            print(f"{path.name}: belge {added.document_id}, {added.chunks} parça")
            if not added.chunks:
                print("  Hiç metin okunamadı. Dosya saklandı, bot bu belgeden cevap veremez.")
            for warning in added.warnings:
                print(f"  {warning}")


if __name__ == "__main__":
    main()
