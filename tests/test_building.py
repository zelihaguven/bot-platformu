"""Bot kurma sayfası gerçek DB'de, elde üretilen dosyalar ve sahte vektörlerle denenir."""

import re
from collections.abc import Sequence
from contextlib import nullcontext
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from test_ingest import LONG, make_pdf

from bot.building import parse_glossary
from bot.model import ModelUnavailable
from bot.reading import Page, PageReader, ReadPage, TextLayerReader
from bot.stand_in import StandInModel
from bot.web.app import create_app
from bot.web.sidebar import read_sidebar


def fake_embed(texts: Sequence[str]) -> list[list[float]]:
    return [[1.0] * 1024 for _ in texts]


@pytest.fixture
def owner(db: psycopg.Connection) -> str:
    db.execute("INSERT INTO users (name, department) VALUES ('Sahip', 'Dikim'), ('Diğer', NULL)")
    return _user(db, "Sahip")


@pytest.fixture
def client(db: psycopg.Connection) -> TestClient:
    return _client(db, TextLayerReader())


def _client(db: psycopg.Connection, reader: PageReader) -> TestClient:
    app = create_app(
        lambda: nullcontext(db),
        fake_embed,
        StandInModel(),
        reader,
        None,
        test_model=True,
    )
    return TestClient(app, base_url="http://localhost")


def _user(db: psycopg.Connection, name: str) -> str:
    row = db.execute("SELECT id FROM users WHERE name = %s", (name,)).fetchone()
    assert row is not None
    return str(row[0])


def _create(client: TestClient, user: str, glossary: str = "") -> str:
    """Kurulan botun sayfasının adresi."""
    fields = {
        "user": user,
        "name": "Depo botu",
        "instructions": "Kısa yaz.",
        "icon": "leaf",
        "glossary": glossary,
    }
    return client.post("/bots", data=fields).url.path


def _upload(client: TestClient, page: str, user: str, *paths: Path, visibility: str) -> str:
    return client.post(
        f"{page}/upload",
        data={"user": user, "visibility": visibility},
        files=[("files", (path.name, path.read_bytes())) for path in paths],
    ).text


def test_new_bot_is_private_and_keeps_its_own_glossary(
    db: psycopg.Connection, client: TestClient, owner: str
) -> None:
    page = _create(client, owner, "raf = shelf\n\n koli=box ")

    assert db.execute("SELECT name, owner_id FROM bots").fetchall() == [("Depo botu", int(owner))]
    html = client.get(page, params={"user": owner}).text
    assert "koli = box\nraf = shelf" in html

    fields = {
        "user": owner,
        "name": "Yeni ad",
        "instructions": "Uzun yaz.",
        "icon": "leaf",
        "glossary": "",
    }
    assert "Yeni ad" in client.post(page, data=fields).text
    assert db.execute("SELECT FROM glossary_terms").fetchone() is None


def test_wrong_glossary_line_is_told_and_the_text_is_kept(
    db: psycopg.Connection, client: TestClient, owner: str
) -> None:
    fields = {
        "user": owner,
        "name": "Depo",
        "instructions": "Yaz.",
        "icon": "leaf",
        "glossary": "raf shelf",
    }
    reply = client.post("/bots", data=fields)

    assert reply.status_code == 422
    assert "biçiminde olmalı: raf shelf" in reply.text and 'value="Depo"' in reply.text
    assert db.execute("SELECT FROM bots").fetchone() is None


def test_glossary_equivalent_may_contain_an_equals_sign() -> None:
    assert parse_glossary("a = b = c\na = b = c") == [("a", "b = c")]


def test_upload_tells_which_pages_could_not_be_read(
    db: psycopg.Connection, client: TestClient, owner: str, tmp_path: Path
) -> None:
    page = _create(client, owner)
    partly = make_pdf(tmp_path / "Kitap.pdf", [[LONG] * 4, []])
    image = make_pdf(tmp_path / "Resim.pdf", [[]])

    html = _upload(client, page, owner, partly, image, visibility="department")

    assert "tam okunamadı: sayfa 2" in html
    assert html.count("Hiç yazı okunamadı") == 1
    assert db.execute("SELECT DISTINCT visibility, department FROM documents").fetchall() == [
        ("department", "Dikim")
    ]


def test_an_unreachable_model_is_told_on_the_form(
    db: psycopg.Connection, owner: str, tmp_path: Path
) -> None:
    class NoService:
        def read(self, page: Page) -> ReadPage:
            raise ModelUnavailable("Model servisine ulaşılamadı")

    client = _client(db, NoService())
    paper = make_pdf(tmp_path / "K.pdf", [[]])

    html = _upload(client, _create(client, owner), owner, paper, visibility="private")

    assert "Yüklenmedi. Model servisine ulaşılamadı" in html


def test_a_bad_file_does_not_stop_the_others(
    client: TestClient, owner: str, tmp_path: Path
) -> None:
    page = _create(client, owner)
    broken, unknown = tmp_path / "Bozuk.pdf", tmp_path / "not.txt"
    broken.write_bytes(b"pdf")
    unknown.write_bytes(b"metin")
    good = make_pdf(tmp_path / "Kitap.pdf", [[LONG] * 4])

    html = _upload(client, page, owner, broken, unknown, good, visibility="private")

    assert "açılamadı: Bozuk.pdf" in html and "yüklenebilir: not.txt" in html
    assert "<p>Kitap</p>" in html


def test_document_can_be_taken_out_and_added_back_from_the_library(
    client: TestClient, owner: str, db: psycopg.Connection, tmp_path: Path
) -> None:
    page = _create(client, owner)
    _upload(client, page, owner, make_pdf(tmp_path / "K.pdf", [[LONG] * 4]), visibility="private")
    (document,) = db.execute("SELECT id FROM documents").fetchone() or (0,)
    fields = {"user": owner, "document": str(document)}

    emptied = client.post(f"{page}/detach", data=fields).text
    assert "Kütüphaneden ekle" in emptied and "genel bilgiyle cevap vermez" in emptied
    assert "<p>K</p>" in client.post(f"{page}/attach", data=fields).text


def test_only_the_owner_can_change_a_bot(
    db: psycopg.Connection, client: TestClient, owner: str, tmp_path: Path
) -> None:
    page = _create(client, owner)
    db.execute("UPDATE bots SET owner_id = NULL")
    other = _user(db, "Diğer")
    fields = {"user": other, "name": "x", "instructions": "x", "icon": "leaf", "document": "1"}

    assert client.get(page, params={"user": other}).status_code == 403
    for path in (page, f"{page}/attach", f"{page}/detach"):
        assert client.post(path, data=fields).status_code == 403
    _upload(client, page, other, make_pdf(tmp_path / "K.pdf", [[LONG] * 4]), visibility="private")
    assert db.execute("SELECT FROM documents").fetchone() is None


def test_old_instructions_can_be_brought_back(
    db: psycopg.Connection, client: TestClient, owner: str
) -> None:
    page = _create(client, owner)
    fields = {"user": owner, "name": "Depo botu", "icon": "leaf"}
    client.post(page, data=fields | {"instructions": "Uzun yaz.\nHer şeyi anlat."})
    client.post(page, data=fields | {"instructions": "Uzun yaz.\r\nHer şeyi anlat."})

    shown = client.get(page, params={"user": owner}).text
    links = re.findall(r"old=(\d+)", shown)
    assert len(links) == 1  # yalnız satır sonu değişen kayıt yeni bir hal değildir

    old = client.get(page, params={"user": owner, "old": links[0]}).text
    assert "Kısa yaz.</textarea>" in old
    assert _instructions(db) == "Uzun yaz.\r\nHer şeyi anlat."  # kaydedilmeden bot değişmez

    client.post(page, data=fields | {"instructions": "Kısa yaz."})
    assert _instructions(db) == "Kısa yaz."
    again = client.get(page, params={"user": owner}).text
    assert len(re.findall(r"old=\d+", again)) == 2  # geri getirmek de geri alınabilir


def test_old_instructions_of_another_bot_or_a_copy_are_not_shown(
    db: psycopg.Connection, client: TestClient, owner: str
) -> None:
    page = _create(client, owner)
    fields = {"user": owner, "name": "Depo botu", "icon": "leaf", "instructions": "Yeni."}
    client.post(page, data=fields)
    row = db.execute("SELECT id FROM old_instructions").fetchone()
    assert row is not None
    db.execute("UPDATE bots SET owner_id = NULL")
    copy = client.post(f"{page}/copy", data={"user": _user(db, "Diğer")}).text
    mine = _create(client, owner)

    assert "Kısa yaz." not in copy
    text = client.get(mine, params={"user": owner, "old": row[0]}).text
    assert "Önceki halleri" not in text


def _instructions(db: psycopg.Connection) -> str:
    row = db.execute("SELECT instructions FROM bots").fetchone()
    assert row is not None
    return str(row[0])


def test_a_hidden_document_is_neither_listed_nor_added(
    db: psycopg.Connection, client: TestClient, owner: str
) -> None:
    page = _create(client, owner)
    (document,) = db.execute(
        "INSERT INTO documents (owner_id, title) VALUES (%s, 'Gizli') RETURNING id",
        (_user(db, "Diğer"),),
    ).fetchone() or (0,)

    assert "Gizli" not in client.get(page, params={"user": owner}).text
    client.post(f"{page}/attach", data={"user": owner, "document": str(document)})
    assert db.execute("SELECT FROM bot_documents").fetchone() is None


def test_icon_is_kept_and_an_unknown_one_is_refused(
    db: psycopg.Connection, client: TestClient, owner: str
) -> None:
    page = _create(client, owner)
    fields = {"user": owner, "name": "Depo", "instructions": "Yaz.", "icon": "cloud"}

    client.post(page, data=fields)
    assert client.post(page, data=fields | {"icon": "roket"}).status_code == 422
    assert db.execute("SELECT icon FROM bots").fetchall() == [("cloud",)]


def test_pinned_bot_comes_first_only_for_that_person(
    db: psycopg.Connection, client: TestClient, owner: str
) -> None:
    client.post(
        "/bots", data={"user": owner, "name": "Arşiv", "instructions": "Yaz.", "icon": "leaf"}
    )
    page = _create(client, owner)
    db.execute("UPDATE bots SET owner_id = NULL")
    bot, other = int(page.rsplit("/", 1)[1]), int(_user(db, "Diğer"))

    client.post(f"{page}/pin", data={"user": owner, "pinned": "true"})
    client.post(f"{page}/pin", data={"user": owner, "pinned": "true"})

    assert _listed(db, int(owner)) == [("Depo botu", True), ("Arşiv", False)]
    assert _listed(db, other) == [("Arşiv", False), ("Depo botu", False)]

    client.post(f"{page}/pin", data={"user": owner, "pinned": "false"})
    assert _listed(db, int(owner)) == [("Arşiv", False), ("Depo botu", False)]

    client.post(f"{page}/pin", data={"user": str(other), "pinned": "true"})
    db.execute("UPDATE bots SET owner_id = %s WHERE id = %s", (owner, bot))
    assert _listed(db, other) == [("Arşiv", False)]


def test_a_bot_one_cannot_use_is_not_pinned(
    db: psycopg.Connection, client: TestClient, owner: str
) -> None:
    page = _create(client, owner)
    client.post(f"{page}/pin", data={"user": _user(db, "Diğer"), "pinned": "true"})
    assert db.execute("SELECT FROM pinned_bots").fetchone() is None


def _listed(db: psycopg.Connection, user: int) -> list[tuple[str, bool]]:
    return [(bot.name, bot.pinned) for bot in read_sidebar(db, user).bots]


def test_another_site_cannot_send_a_form(
    db: psycopg.Connection, client: TestClient, owner: str
) -> None:
    fields = {"user": owner, "name": "x", "instructions": "x", "icon": "leaf"}
    reply = client.post("/bots", data=fields, headers={"sec-fetch-site": "cross-site"})

    assert reply.status_code == 403
    assert db.execute("SELECT FROM bots").fetchone() is None
