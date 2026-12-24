"""Belgeyi okur, parçalar, vektörünü çıkarır ve kütüphaneye yazar."""

import argparse
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

import psycopg
from docx.opc.exceptions import PackageNotFoundError
from pypdfium2 import PdfiumError

from bot.chunking import build_chunks
from bot.document import Chunk, DocumentMeta, Element
from bot.embedding import Embed, Vector, embedder
from bot.excel import parse_workbook
from bot.model import ModelUnavailable
from bot.plain import parse_plain
from bot.reading import PAGE_KINDS, PageReader, read_pdf
from bot.text import guess_language
from bot.tika import TIKA_KINDS, read_with_tika
from bot.vision import page_reader
from bot.word import parse_word

_PARSERS = {
    ".docx": parse_word,
    ".xlsx": parse_workbook,
    ".xlsm": parse_workbook,
    ".txt": parse_plain,
    ".md": parse_plain,
}
_BROKEN = "Dosya bozuk ya da şifreli, açılamadı: {}"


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


def readable_kinds() -> list[str]:
    """Bu kurulumda yüklenebilen dosya uzantıları."""
    return sorted([*PAGE_KINDS, *_PARSERS, *(TIKA_KINDS if "TIKA_URL" in os.environ else ())])


def add_document(
    db: psycopg.Connection,
    path: Path,
    user_id: int,
    reader: PageReader,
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
    content = _prepare(path, reader, embed)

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
    reader: PageReader,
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
        content = _prepare(path, reader, embed)

    with db.transaction(), db.cursor() as cursor:
        _write_content(cursor, document_id, name, content)
    return Added(document_id, len(content.chunks), content.warnings)


def _prepare(path: Path, reader: PageReader, embed: Embed) -> _Content:
    elements, warnings = _read(path, reader)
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
        "INSERT INTO chunks (document_id, page, section, sheet_row, content, numbers_unconfirmed, "
        "embedding, terms) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, search_terms(%s::regconfig, %s))",
        [
            (
                document_id,
                chunk.location.page,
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


def _read(path: Path, reader: PageReader) -> tuple[list[Element], list[str]]:
    kind = path.suffix.lower()
    if kind in PAGE_KINDS:
        try:
            pages = read_pdf(path, reader)
        except PdfiumError as error:
            raise ValueError(_BROKEN.format(path.name)) from error
        missing = ", ".join(str(page.number) for page in pages if not page.complete)
        warnings = [f"Resim ya da tablo var, tam okunamadı: sayfa {missing}"] if missing else []
        return [element for page in pages for element in page.elements], warnings
    parse = read_with_tika if kind in TIKA_KINDS else _PARSERS.get(kind)
    if parse is None:
        raise ValueError(f"Bu dosya türü yüklenemiyor: {path.name}")
    try:
        return parse(path)
    except (BadZipFile, KeyError, PackageNotFoundError) as error:
        raise ValueError(_BROKEN.format(path.name)) from error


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
    reader = page_reader()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as db:
        for path in options.files:
            try:
                added = add_document(
                    db,
                    path,
                    options.owner,
                    reader,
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
