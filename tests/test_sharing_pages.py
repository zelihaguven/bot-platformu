"""Paylaşma, kopya ve silme düğmelerinin gittiği sayfalar; kurallar test_sharing.py'de."""

import re
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from test_building import _client, _create, _upload, _user
from test_ingest import LONG, make_pdf

from bot.building import BotText, create_bot
from bot.reading import TextLayerReader
from bot.web.sidebar import Bot, read_sidebar


@pytest.fixture
def client(db: psycopg.Connection) -> TestClient:
    db.execute(
        "INSERT INTO users (name, department, is_admin) VALUES "
        "('Ayşe', 'Dikim', false), ('Bora', 'Satış', false), ('Yönetici', 'Dikim', true)"
    )
    return _client(db, TextLayerReader())


def _bots(db: psycopg.Connection, name: str) -> list[Bot]:
    return read_sidebar(db, int(_user(db, name))).bots


def _pdf(folder: Path, name: str) -> Path:
    return make_pdf(folder / f"{name}.pdf", [[LONG] * 4])


def _buttons(html: str) -> set[str]:
    return set(re.findall(r'action="/bots/\d+/(close|delete-document|delete|detach)"', html))


@pytest.mark.parametrize(("answer", "arrived"), [("true", ["İğne"]), ("false", [])])
def test_bot_is_shared_after_the_documents_are_shown_and_confirmed(
    db: psycopg.Connection, client: TestClient, tmp_path: Path, answer: str, arrived: list[str]
) -> None:
    sender, to = _user(db, "Ayşe"), _user(db, "Bora")
    page = _create(client, sender)
    _upload(client, page, sender, _pdf(tmp_path, "İğne"), visibility="private")

    chosen = client.get(f"{page}/share", params={"user": sender, "to": to}).text
    assert "Depo botu botunu Bora ile paylaşmaya emin misin?" in chosen and "İğne" in chosen
    assert not re.search(r'name="with_documents"[^>]*checked', chosen)
    assert _bots(db, "Bora") == []

    documents = re.findall(r'name="document" value="(\d+)"', chosen)
    _upload(client, page, sender, _pdf(tmp_path, "Sonradan"), visibility="private")
    fields = {"user": sender, "to": to, "document": documents, "with_documents": answer}
    assert "Bora ile paylaşıldı" in client.post(f"{page}/share", data=fields).text

    (copy,) = _bots(db, "Bora")
    assert copy.editable and copy.documents == arrived


def test_a_document_the_share_opens_says_who_sees_it_today(
    db: psycopg.Connection, client: TestClient, tmp_path: Path
) -> None:
    sender, other, colleague = (_user(db, name) for name in ("Ayşe", "Bora", "Yönetici"))
    page = _create(client, sender)
    for name, visibility in (("Kendi", "private"), ("Dikim", "department"), ("Herkes", "company")):
        _upload(client, page, sender, _pdf(tmp_path, name), visibility=visibility)

    def opened(to: str) -> list[tuple[str, str]]:
        confirmation = client.get(f"{page}/share", params={"user": sender, "to": to}).text
        marks = r'<li>(\S+)<p class="unread">Şu an görebilen: (.*?)\. Paylaşınca'
        return re.findall(marks, confirmation)

    assert opened(other) == [("Dikim", "Dikim departmanı"), ("Kendi", "yalnız sen")]
    assert opened(colleague) == [("Kendi", "yalnız sen")]


def test_shared_bot_shows_its_sender_and_is_new_until_opened(
    db: psycopg.Connection, client: TestClient
) -> None:
    sender, to = _user(db, "Ayşe"), _user(db, "Bora")
    page = _create(client, sender)
    client.post(f"{page}/share", data={"user": sender, "to": to})
    _create(client, to)
    shared = next(bot for bot in _bots(db, "Bora") if bot.shared_by)

    home = client.get("/", params={"user": to}).text
    mine, group = home.split("<h2>Seninle paylaşılanlar</h2>")
    assert shared.shared_by == "Ayşe" and "Yeni geldi" not in mine
    assert group.index("Ayşe") < group.index("Yeni geldi")
    assert "Seninle paylaşılanlar" not in client.get("/", params={"user": sender}).text

    client.get("/", params={"user": sender, "bot": shared.id})
    assert "Yeni geldi" in client.get("/", params={"user": to}).text
    opened = client.get("/", params={"user": to, "bot": shared.id}).text
    assert "Yeni geldi" not in opened and "Ayşe paylaştı" in opened


def test_only_an_own_bot_has_a_share_page(db: psycopg.Connection, client: TestClient) -> None:
    page = _create(client, _user(db, "Ayşe"))
    text = BotText("Şirket botu", "Kısa yaz.", [], "drop")
    company = create_bot(db, int(_user(db, "Yönetici")), text, company=True)

    for address, name in ((page, "Bora"), (f"/bots/{company}", "Yönetici")):
        reply = client.get(f"{address}/share", params={"user": _user(db, name)})
        assert reply.status_code == 403


def test_company_bot_is_offered_as_a_copy_and_the_copy_opens_for_editing(
    db: psycopg.Connection, client: TestClient
) -> None:
    text = BotText("Şirket botu", "Kısa yaz.", [], "drop")
    bot = create_bot(db, int(_user(db, "Yönetici")), text, company=True)
    user = _user(db, "Yönetici")

    talk = client.get("/", params={"user": user, "bot": bot}).text
    assert f'action="/bots/{bot}/copy"' in talk and "/share?" not in talk
    assert (
        f"/bots/{bot}?user"
        not in client.get("/", params={"user": _user(db, "Bora"), "bot": bot}).text
    )

    opened = client.post(f"/bots/{bot}/copy", data={"user": user})
    assert opened.status_code == 200 and opened.url.path != f"/bots/{bot}"
    assert "Kısa yaz." in opened.text and "Şirket botu kopyası" in opened.text
    assert opened.text.count(f'href="{opened.url.path}/share?user={user}"') == 2
    kept = client.get("/", params={"user": user, "bot": opened.url.path.split("/")[-1]}).text
    assert "/share?" in kept and "/copy" not in kept


def test_deleting_a_company_bot_warns_that_everyone_loses_it(
    db: psycopg.Connection, client: TestClient
) -> None:
    admin = _user(db, "Yönetici")
    text = BotText("Şirket botu", "Kısa yaz.", [], "drop")
    company = create_bot(db, int(admin), text, company=True)

    warned = [
        "kullanan herkesten silinir" in client.get(page, params={"user": admin}).text
        for page in (f"/bots/{company}", _create(client, admin))
    ]
    assert warned == [True, False]


def test_only_the_admin_can_delete_a_company_bot_even_by_a_direct_request(
    db: psycopg.Connection, client: TestClient
) -> None:
    admin = _user(db, "Yönetici")
    text = BotText("Şirket botu", "Kısa yaz.", [], "drop")
    company = create_bot(db, int(admin), text, company=True)
    left = "SELECT count(*) FROM bots WHERE id = %s"

    for name in ("Ayşe", "Bora"):
        reply = client.post(f"/bots/{company}/delete", data={"user": _user(db, name)})
        assert reply.status_code == 403
        assert db.execute(left, (company,)).fetchone() == (1,)

    client.post(f"/bots/{company}/delete", data={"user": admin})
    assert db.execute(left, (company,)).fetchone() == (0,)


def test_admin_builds_a_department_bot_and_its_documents_open_to_that_department(
    db: psycopg.Connection, client: TestClient, tmp_path: Path
) -> None:
    admin = _user(db, "Yönetici")
    fields = {
        "user": admin,
        "name": "Satış botu",
        "instructions": "Kısa yaz.",
        "icon": "leaf",
        "company": "1",
        "department": "Satış",
    }
    page = client.post("/bots", data=fields)

    assert "Görebilecekler: Satış departmanı" in page.text
    assert 'name="visibility"' not in page.text
    # Formda sorulmayan seçim gelse de belge departmanda kalır.
    _upload(client, page.url.path, admin, _pdf(tmp_path, "Liste"), visibility="company")
    assert [bot.documents for bot in _bots(db, "Bora")] == [["Liste"]]
    assert _bots(db, "Ayşe") == []

    unknown = client.post("/bots", data=fields | {"department": "Uzay"})
    assert unknown.status_code == 422 and "Böyle bir departman yok." in unknown.text


def test_company_choice_is_shown_and_open_only_to_admins(
    db: psycopg.Connection, client: TestClient
) -> None:
    asked = {
        name: client.get("/bots/new", params={"user": _user(db, name)}).text
        for name in ("Ayşe", "Yönetici")
    }
    assert 'name="company"' not in asked["Ayşe"] and 'name="company"' in asked["Yönetici"]

    fields = {"user": _user(db, "Ayşe"), "name": "A", "instructions": "B", "icon": "leaf"}
    assert client.post("/bots", data=fields | {"company": "1"}).status_code == 403


def test_document_actions_follow_who_owns_it_and_who_sees_it(
    db: psycopg.Connection, client: TestClient, tmp_path: Path
) -> None:
    sender, to = _user(db, "Ayşe"), _user(db, "Bora")
    page = _create(client, sender)
    alone = _upload(client, page, sender, _pdf(tmp_path, "İğne"), visibility="private")
    assert _buttons(alone) == {"delete", "delete-document", "detach"}

    preview = client.get(f"{page}/share", params={"user": sender, "to": to}).text
    documents = re.findall(r'name="document" value="(\d+)"', preview)
    fields = {"user": sender, "to": to, "document": documents, "with_documents": "true"}
    client.post(f"{page}/share", data=fields)
    shared = client.get(page, params={"user": sender}).text
    assert "Görebilen: sen ve paylaştığın 1 kişi" in shared and "2 bottan" in shared
    assert "close" in _buttons(shared)

    (copy,) = _bots(db, "Bora")
    received = client.get(f"/bots/{copy.id}", params={"user": to}).text
    assert _buttons(received) == {"delete", "detach"}

    closed = client.post(f"{page}/close", data={"user": sender, "document": documents[0]})
    assert "close" not in _buttons(closed.text)
    assert _bots(db, "Bora")[0].documents == []

    gone = client.post(f"{page}/delete-document", data={"user": sender, "document": documents[0]})
    assert "İğne" not in gone.text
    home = client.post(f"{page}/delete", data={"user": sender})
    assert home.url.path == "/" and _bots(db, "Ayşe") == []
