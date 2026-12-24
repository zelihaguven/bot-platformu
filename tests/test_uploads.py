"""Yükleme sırası gerçek veritabanında; arkadaki okuyucu testte elle bir adım ilerletilir."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import psycopg
from fastapi.testclient import TestClient
from people import People
from test_ingest import LONG, fake_embed, make_pdf
from test_web import _client

from bot.embedding import Purpose, without_vectors
from bot.model import ModelUnavailable
from bot.reading import TextLayerReader
from bot.uploads import read_next, resume_uploads


def _send(
    client: TestClient, people: People, files: dict[str, bytes], visibility: str = "private"
) -> Any:
    response = client.post(
        f"/api/bots/{people.bot}/uploads?user={people.ayse}",
        files=[("files", item) for item in files.items()],
        data={"visibility": visibility},
    )
    assert response.status_code == 202, response.text
    return response.json()


def _uploads(client: TestClient, people: People) -> list[tuple[str, str]]:
    found = client.get(f"/api/bots/{people.bot}/uploads?user={people.ayse}").json()
    return [(item["name"], item["state"]) for item in found]


def _titles(client: TestClient, people: People) -> set[str]:
    form = client.get(f"/api/bots/{people.bot}?user={people.ayse}").json()
    return {document["title"] for document in form["documents"]}


def _pdf(folder: Path) -> bytes:
    return make_pdf(folder / "x.pdf", [[LONG] * 4]).read_bytes()


def test_files_become_documents_one_by_one(
    db: psycopg.Connection, people: People, tmp_path: Path
) -> None:
    client, pdf = _client(db), _pdf(tmp_path)
    _send(client, people, {"Yeni.pdf": pdf, "Bozuk.pdf": b"x", "not.exe": b"x"}, "department")
    assert _uploads(client, people) == [
        ("Yeni.pdf", "waiting"),
        ("Bozuk.pdf", "waiting"),
        ("not.exe", "failed"),
    ]

    assert read_next(db, TextLayerReader(), fake_embed)
    assert "Yeni" in _titles(client, people)
    row = db.execute("SELECT visibility, department FROM documents WHERE title = 'Yeni'").fetchone()
    assert row == ("department", "Dikim")

    assert read_next(db, TextLayerReader(), fake_embed)
    assert not read_next(db, TextLayerReader(), fake_embed)
    assert _uploads(client, people) == [("Bozuk.pdf", "failed"), ("not.exe", "failed")]


def test_reading_state_is_seen_and_the_reason_of_a_failure_is_kept(
    db: psycopg.Connection, people: People, tmp_path: Path
) -> None:
    client = _client(db)
    _send(client, people, {"Yeni.pdf": _pdf(tmp_path)})
    seen: list[list[tuple[str, str]]] = []

    def embed(texts: Sequence[str], purpose: Purpose) -> list[list[float]]:
        seen.append(_uploads(client, people))
        raise ModelUnavailable("Model servisi cevap vermiyor")

    read_next(db, TextLayerReader(), embed)

    assert seen == [[("Yeni.pdf", "reading")]]
    (failed,) = client.get(f"/api/bots/{people.bot}/uploads?user={people.ayse}").json()
    assert failed["message"] == "Model servisi cevap vermiyor"
    _send(client, people, {"Yeni.pdf": _pdf(tmp_path)})
    assert _uploads(client, people) == [("Yeni.pdf", "waiting")]


def test_interrupted_file_is_tried_once_more_and_then_given_up(
    db: psycopg.Connection, people: People, tmp_path: Path
) -> None:
    client = _client(db)
    _send(client, people, {"Yeni.pdf": _pdf(tmp_path)})
    states = []
    for _ in range(2):
        db.execute("UPDATE uploads SET started_at = now(), tries = tries + 1")
        resume_uploads(db)
        states += [state for _, state in _uploads(client, people)]
    assert states == ["waiting", "failed"]


def test_only_the_bots_owner_sees_and_removes_uploads(
    db: psycopg.Connection, people: People, tmp_path: Path
) -> None:
    client = _client(db)
    (upload,) = _send(client, people, {"Yeni.pdf": _pdf(tmp_path)})
    address, other = f"/api/bots/{people.bot}/uploads", f"user={people.bora}"
    assert client.get(f"{address}?{other}").status_code == 403
    pdf = [("files", ("a.pdf", b"x"))]
    assert client.post(f"{address}?{other}", files=pdf).status_code == 403
    assert client.delete(f"/api/uploads/{upload['id']}?{other}").status_code == 403
    assert client.delete(f"/api/uploads/{upload['id']}?user={people.ayse}").status_code == 204
    assert _uploads(client, people) == []


def test_bot_deleted_while_its_file_is_read_leaves_nothing(
    db: psycopg.Connection, people: People, tmp_path: Path
) -> None:
    _send(_client(db), people, {"Yeni.pdf": _pdf(tmp_path)})

    def embed(texts: Sequence[str], purpose: Purpose) -> Sequence[list[float] | None]:
        db.execute("DELETE FROM bots WHERE id = %s", (people.bot,))
        return without_vectors(texts, purpose)

    assert read_next(db, TextLayerReader(), embed)
    assert db.execute("SELECT count(*) FROM documents WHERE title = 'Yeni'").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM uploads").fetchone() == (0,)
