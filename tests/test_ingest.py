"""Yükleme, elde üretilen küçük PDF'lerle ve sahte vektörlerle denenir."""

from collections.abc import Sequence
from pathlib import Path

import psycopg
import pytest
from PIL import Image
from shared_tika import MODEL, TIKA

from bot.ingest import Added, add_document, read_again
from bot.vision import UNREAD_MARK

LONG = "The needle must be changed after every shift and for each new style."


def make_pdf(path: Path, pages: Sequence[Sequence[str]], drawing: str = "") -> Path:
    """Her sayfası verilen satırlardan oluşan PDF; boş sayfa resim sayfasının yerini tutar.
    `drawing` her sayfaya eklenen PDF çizim komutlarıdır."""
    kids = " ".join(f"{4 + 2 * index} 0 R" for index in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for index, lines in enumerate(pages):
        text = " ".join(f"({line}) Tj T*" for line in lines)
        stream = f"{drawing} BT /F1 10 Tf 14 TL 40 700 Td {text} ET"
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * index} 0 R >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    body = "%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    body += (
        f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF"
    )
    path.write_bytes(body.encode("latin-1"))
    return path


def fake_embed(texts: Sequence[str], purpose: str) -> list[list[float]]:
    return [[1.0] * 1024 for _ in texts]


@pytest.fixture
def filled(db: psycopg.Connection) -> psycopg.Connection:
    db.execute("INSERT INTO users (name) VALUES ('A'), ('B')")
    db.execute(
        "INSERT INTO bots (owner_id, name, instructions) "
        "SELECT id, 'Bot ' || name, '' FROM users ORDER BY id"
    )
    return db


def _add(db: psycopg.Connection, path: Path, bot: str | None = None) -> Added:
    (owner_id,) = db.execute("SELECT id FROM users WHERE name = 'A'").fetchone() or (None,)
    (bot_id,) = db.execute("SELECT id FROM bots WHERE name = %s", (bot,)).fetchone() or (None,)
    assert owner_id is not None
    return add_document(db, path, owner_id, TIKA, fake_embed, bot_id=bot_id)


def test_uploaded_document_is_found_with_its_page(
    filled: psycopg.Connection, tmp_path: Path
) -> None:
    path = make_pdf(tmp_path / "Kitap.pdf", [["Fabric is stored in a dry room"], [LONG] * 4])

    added = _add(filled, path, bot="Bot A")

    assert added.warnings == ["Resim ya da tablo var, tam okunamadı: sayfa 1"]
    rows = filled.execute(
        "SELECT d.title, d.visibility, d.language::text, c.page FROM search_words("
        "(SELECT id FROM users WHERE name = 'A'), (SELECT id FROM bots WHERE name = 'Bot A'), "
        "'needles', 5) s JOIN chunks c ON c.id = s.chunk_id "
        "JOIN documents d ON d.id = c.document_id"
    ).fetchall()
    assert rows == [("Kitap", "private", "english", 2)]


def test_the_model_reads_the_picture_pages(filled: psycopg.Connection, tmp_path: Path) -> None:
    MODEL.reply = "Seen"
    added = _add(filled, make_pdf(tmp_path / "resim.pdf", [[], [LONG] * 4]))

    assert added.warnings == []
    chunks = filled.execute("SELECT page, content FROM chunks ORDER BY page").fetchall()
    assert chunks == [(1, "Seen"), (2, " ".join([LONG] * 4))]


def test_an_image_only_document_is_kept_with_its_original_file(
    filled: psycopg.Connection, tmp_path: Path
) -> None:
    path = make_pdf(tmp_path / "resim.pdf", [[]])

    added = _add(filled, path, bot="Bot A")

    assert added.chunks == 0
    row = filled.execute(
        "SELECT f.name, f.content, d.unread FROM documents d "
        "JOIN document_files f ON f.document_id = d.id JOIN bot_documents b ON b.document_id = d.id"
    ).fetchone()
    assert row == (
        "resim.pdf",
        path.read_bytes(),
        ["Resim ya da tablo var, tam okunamadı: sayfa 1"],
    )


def test_a_document_cannot_be_added_to_someone_elses_bot(
    filled: psycopg.Connection, tmp_path: Path
) -> None:
    with pytest.raises(PermissionError):
        _add(filled, make_pdf(tmp_path / "a.pdf", [[LONG] * 4]), bot="Bot B")

    assert filled.execute("SELECT count(*) FROM documents").fetchone() == (0,)


def test_an_unread_page_is_read_later_from_the_stored_file(
    filled: psycopg.Connection, tmp_path: Path
) -> None:
    path = make_pdf(tmp_path / "resim.pdf", [[LONG] * 4, []])
    added = _add(filled, path, bot="Bot A")
    path.unlink()

    MODEL.reply = "Seen"
    again = read_again(filled, added.document_id, TIKA, fake_embed)

    assert again == Added(added.document_id, 2, [])
    assert filled.execute("SELECT content FROM chunks ORDER BY page").fetchall() == [
        (" ".join([LONG] * 4),),
        ("Seen",),
    ]
    assert filled.execute("SELECT unread FROM documents").fetchone() == ([],)
    assert filled.execute("SELECT count(*) FROM bot_documents").fetchone() == (1,)


def test_an_empty_second_reading_keeps_the_first(
    filled: psycopg.Connection, tmp_path: Path
) -> None:
    MODEL.reply = "Seen"
    added = _add(filled, make_pdf(tmp_path / "a.pdf", [[]]))

    MODEL.reply = UNREAD_MARK
    with pytest.raises(ValueError, match="eskisi korundu"):
        read_again(filled, added.document_id, TIKA, fake_embed)

    assert filled.execute("SELECT count(*) FROM chunks").fetchone() == (added.chunks,)


def test_the_same_file_name_replaces_the_document_in_every_bot(
    filled: psycopg.Connection, tmp_path: Path
) -> None:
    path = tmp_path / "Kitap.pdf"
    old = _add(filled, make_pdf(path, [[LONG] * 4, [LONG] * 4]), bot="Bot A")
    filled.execute(
        "INSERT INTO bot_documents SELECT id, %s FROM bots WHERE name = 'Bot B'", (old.document_id,)
    )

    new = _add(filled, make_pdf(path, [["Fabric is stored in a dry room"] * 8]), bot="Bot A")

    assert new.document_id == old.document_id
    assert filled.execute("SELECT content FROM document_files").fetchall() == [(path.read_bytes(),)]
    chunks = filled.execute("SELECT content FROM chunks").fetchall()
    assert chunks and all("dry room" in text and "needle" not in text for (text,) in chunks)
    assert filled.execute("SELECT count(*) FROM bot_documents").fetchone() == (2,)


def test_a_file_with_the_same_name_in_another_bot_is_a_separate_document(
    filled: psycopg.Connection, tmp_path: Path
) -> None:
    filled.execute(
        "INSERT INTO bots (owner_id, name, instructions) SELECT id, 'Bot C', '' "
        "FROM users WHERE name = 'A'"
    )
    path = make_pdf(tmp_path / "Kitap.pdf", [[LONG] * 4])

    assert (
        _add(filled, path, bot="Bot A").document_id != _add(filled, path, bot="Bot C").document_id
    )


def test_someone_elses_document_is_not_replaced(filled: psycopg.Connection, tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "Kitap.pdf", [[LONG] * 4])
    old = _add(filled, path, bot="Bot A")
    filled.execute("UPDATE documents SET owner_id = (SELECT id FROM users WHERE name = 'B')")

    assert _add(filled, path, bot="Bot A").document_id != old.document_id


def test_an_unreadable_new_file_does_not_replace_a_readable_one(
    filled: psycopg.Connection, tmp_path: Path
) -> None:
    path = make_pdf(tmp_path / "Kitap.pdf", [[LONG] * 4])
    old_file = path.read_bytes()
    _add(filled, path, bot="Bot A")

    with pytest.raises(ValueError, match="eskisi korundu"):
        _add(filled, make_pdf(path, [[]]), bot="Bot A")

    assert filled.execute("SELECT content FROM document_files").fetchall() == [(old_file,)]
    assert filled.execute("SELECT count(*) FROM chunks").fetchone() != (0,)


@pytest.mark.parametrize("name", ["foto.PNG", "foto.webp", "not.txt"])
def test_pictures_and_text_files_become_documents(
    filled: psycopg.Connection, tmp_path: Path, name: str
) -> None:
    path = tmp_path / name
    if name.endswith("txt"):
        path.write_text("İğne 8 saatte bir değişir.", encoding="utf-8")
    else:
        Image.new("RGB", (300, 200), "white").save(path)

    MODEL.reply = "Seen"
    added = _add(filled, path, bot="Bot A")

    rows = filled.execute("SELECT content FROM chunks WHERE document_id = %s", (added.document_id,))
    assert rows.fetchall() and not added.warnings
