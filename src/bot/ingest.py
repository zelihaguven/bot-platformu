"""Belgeyi okur, parçalar, vektörünü çıkarır ve kütüphaneye yazar."""

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

import psycopg
from docx.opc.exceptions import PackageNotFoundError
from pypdfium2 import PdfiumError

from bot.chunking import build_chunks
from bot.document import Chunk, DocumentMeta, Element
from bot.embedding import BgeM3, Embed
from bot.excel import parse_workbook
from bot.locating import FindWriting, find_writing, place_chunks
from bot.model import ModelUnavailable
from bot.reading import Area, PageReader, read_pdf
from bot.text import guess_language
from bot.vision import page_reader
from bot.word import parse_word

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
    vectors: list[list[float]]
    areas: list[Area | None]
    language: str
    warnings: list[str]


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
    writing_in: FindWriting = find_writing,
) -> Added:
    """Belge ya bütün parçalarıyla yazılır ya hiç yazılmaz. `bot_id` verilirse o bota bağlanır.
    Hiç metni okunamayan belge de saklanır; okuyucu değişince dosyanın aslından okunur."""
    content = _prepare(path, reader, embed, writing_in)

    with db.transaction(), db.cursor() as cursor:
        row = cursor.execute(
            "INSERT INTO documents (owner_id, title, visibility, department, language, unread) "
            "VALUES (%s, %s, %s, %s, %s::regconfig, %s) RETURNING id",
            (owner_id, path.stem, visibility, department, content.language, content.warnings),
        ).fetchone()
        assert row is not None
        document_id: int = row[0]
        cursor.execute(
            "INSERT INTO document_files VALUES (%s, %s, %s)",
            (document_id, path.name, path.read_bytes()),
        )
        _write_chunks(cursor, document_id, content)
        if bot_id is not None:
            linked = cursor.execute(
                "INSERT INTO bot_documents SELECT id, %s FROM bots WHERE id = %s AND owner_id = %s",
                (document_id, bot_id, owner_id),
            )
            if linked.rowcount == 0:
                raise PermissionError("Belge yalnız kendi botuna eklenebilir")
    return Added(document_id, len(content.chunks), content.warnings)


def read_again(
    db: psycopg.Connection,
    document_id: int,
    reader: PageReader,
    embed: Embed,
    writing_in: FindWriting = find_writing,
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
        content = _prepare(path, reader, embed, writing_in)

    with db.transaction(), db.cursor() as cursor:
        deleted = cursor.execute("DELETE FROM chunks WHERE document_id = %s", (document_id,))
        if deleted.rowcount and not content.chunks:
            raise ValueError(f"Yeni okuma boş çıktı, eskisi korundu: {name}")
        cursor.execute(
            "UPDATE documents SET language = %s::regconfig, unread = %s WHERE id = %s",
            (content.language, content.warnings, document_id),
        )
        _write_chunks(cursor, document_id, content)
    return Added(document_id, len(content.chunks), content.warnings)


def _prepare(path: Path, reader: PageReader, embed: Embed, writing_in: FindWriting) -> _Content:
    elements, warnings = _read(path, reader)
    chunks = build_chunks(elements, DocumentMeta(doc_id=path.stem, title=path.stem))
    if not chunks and not warnings:
        raise ValueError(f"Belge boş: {path.name}")
    vectors = embed([chunk.embed_text for chunk in chunks]) if chunks else []
    areas = place_chunks(path, chunks, writing_in)
    language = guess_language(chunk.text for chunk in chunks)
    return _Content(chunks, vectors, areas, language, warnings)


def _write_chunks(cursor: psycopg.Cursor, document_id: int, content: _Content) -> None:
    cursor.executemany(
        "INSERT INTO chunks (document_id, page, section, sheet_row, content, numbers_unconfirmed, "
        "area, embedding, terms) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, search_terms(%s::regconfig, %s))",
        [
            (
                document_id,
                chunk.location.page,
                chunk.section,
                chunk.location.row,
                chunk.text,
                chunk.numbers_unconfirmed,
                area and list(area),
                str(vector),
                content.language,
                chunk.embed_text,
            )
            for chunk, vector, area in zip(
                content.chunks, content.vectors, content.areas, strict=True
            )
        ],
    )


def _read(path: Path, reader: PageReader) -> tuple[list[Element], list[str]]:
    kind = path.suffix.lower()
    if kind == ".pdf":
        try:
            pages = list(read_pdf(path, reader))
        except PdfiumError as error:
            raise ValueError(_BROKEN.format(path.name)) from error
        missing = ", ".join(str(page.number) for page in pages if not page.complete)
        warnings = [f"Resim olabilir, tam okunamadı: sayfa {missing}"] if missing else []
        return [element for page in pages for element in page.elements], warnings
    office = {".xlsx": parse_workbook, ".xlsm": parse_workbook, ".docx": parse_word}.get(kind)
    if office is None:
        raise ValueError(f"Yalnız PDF, Excel (.xlsx) ve Word (.docx) yüklenebilir: {path.name}")
    try:
        return office(path)
    except (BadZipFile, KeyError, PackageNotFoundError) as error:
        raise ValueError(_BROKEN.format(path.name)) from error


def main() -> None:
    parser = argparse.ArgumentParser(
        description="PDF, Excel ve Word belgelerini kütüphaneye yükler"
    )
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--owner", type=int, required=True, help="belgenin sahibi (users.id)")
    parser.add_argument("--bot", type=int, help="belgenin bağlanacağı bot (bots.id)")
    parser.add_argument(
        "--visibility", choices=["private", "department", "company"], default="private"
    )
    parser.add_argument("--department")
    options = parser.parse_args()

    embed = BgeM3()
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
