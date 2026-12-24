"""Bot kurma, belge ve paylaşma: ekranın çağırdığı uçlar gerçek veritabanında."""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from people import People, upload
from test_web import _client

from bot.web.sidebar import Bot, read_sidebar

TEXT = {"name": "Depo botu", "instructions": "Kısa yaz.", "icon": "leaf"}


@pytest.fixture
def client(db: psycopg.Connection, people: People) -> TestClient:
    return _client(db)


def _create(client: TestClient, user: int, **fields: Any) -> int:
    return int(client.post(f"/api/bots?user={user}", json=TEXT | fields).json()["id"])


def _form(client: TestClient, user: int, bot: int) -> Any:
    return client.get(f"/api/bots/{bot}?user={user}").json()


def _bot(db: psycopg.Connection, user: int, bot: int) -> Bot | None:
    return next((item for item in read_sidebar(db, user).bots if item.id == bot), None)


def test_new_bot_is_private(db: psycopg.Connection, client: TestClient, people: People) -> None:
    bot = _create(client, people.ayse)

    assert db.execute("SELECT owner_id FROM bots WHERE id = %s", (bot,)).fetchone() == (
        people.ayse,
    )
    assert _bot(db, people.admin, bot) is None


def test_document_can_be_taken_out_and_added_back_from_the_library(
    client: TestClient, people: People
) -> None:
    address = f"/api/bots/{people.bot}/documents/{people.own}?user={people.ayse}"

    client.delete(address)
    form = _form(client, people.ayse, people.bot)
    assert [people.own, "Ayşe"] in form["addable"]
    assert people.own not in [document["id"] for document in form["documents"]]

    client.post(
        f"/api/bots/{people.bot}/documents?user={people.ayse}", json={"documents": [people.own]}
    )
    form = _form(client, people.ayse, people.bot)
    assert people.own in [document["id"] for document in form["documents"]]


def test_a_hidden_document_is_neither_listed_nor_added(client: TestClient, people: People) -> None:
    bot = _create(client, people.bora)
    client.post(
        f"/api/bots/{bot}/documents?user={people.bora}",
        json={"documents": [people.own, people.of_company]},
    )

    form = _form(client, people.bora, bot)
    assert [document["id"] for document in form["documents"]] == [people.of_company]
    assert "Ayşe" not in [title for _, title in form["addable"]]


def test_old_instructions_are_kept_and_a_copy_does_not_carry_them(
    client: TestClient, people: People
) -> None:
    bot = _create(client, people.admin, company=True)
    for text in ("Uzun yaz.\nHer şeyi anlat.", "Uzun yaz.\r\nHer şeyi anlat."):
        client.put(f"/api/bots/{bot}?user={people.admin}", json=TEXT | {"instructions": text})

    old = _form(client, people.admin, bot)["old_instructions"]
    # Yalnız satır sonu değişen kayıt yeni bir hal değildir.
    assert [version["instructions"] for version in old] == ["Kısa yaz."]

    copy = client.post(f"/api/bots/{bot}/copy?user={people.bora}").json()["id"]
    assert _form(client, people.bora, copy)["old_instructions"] == []


def test_pinned_bot_comes_first_only_for_that_person(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    first, last = (_create(client, people.admin, name=n, company=True) for n in ("Arşiv", "Zımba"))
    before = [bot.id for bot in read_sidebar(db, people.bora).bots]
    assert before.index(first) < before.index(last)

    for _ in range(2):
        client.put(f"/api/bots/{last}/pin?user={people.bora}", json={"pinned": True})
    assert read_sidebar(db, people.bora).bots[0].id == last
    assert not any(bot.pinned for bot in read_sidebar(db, people.can).bots)

    client.put(f"/api/bots/{last}/pin?user={people.bora}", json={"pinned": False})
    assert [bot.id for bot in read_sidebar(db, people.bora).bots] == before


def test_a_bot_one_cannot_use_is_not_pinned(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    client.put(f"/api/bots/{people.bot}/pin?user={people.bora}", json={"pinned": True})

    assert db.execute("SELECT FROM pinned_bots").fetchone() is None


def test_a_document_the_share_opens_says_who_sees_it_today(
    client: TestClient, people: People
) -> None:
    def opened(to: int) -> list[int]:
        address = f"/api/bots/{people.bot}/share?user={people.ayse}&to={to}"
        return list(client.get(address).json()["opening"])

    assert opened(people.bora) == [people.own]
    own = next(
        document
        for document in _form(client, people.ayse, people.bot)["documents"]
        if document["id"] == people.own
    )
    assert (own["visibility"], own["shared_with"]) == ("private", 0)


def test_only_an_admin_builds_changes_and_deletes_a_company_bot(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    refused = client.post(f"/api/bots?user={people.ayse}", json=TEXT | {"company": True})
    assert refused.status_code == 403

    bot = _create(client, people.admin, company=True)
    seen = _bot(db, people.ayse, bot)
    assert seen and not seen.editable
    assert client.delete(f"/api/bots/{bot}?user={people.ayse}").status_code == 403
    assert client.delete(f"/api/bots/{bot}?user={people.admin}").status_code == 204
    assert _bot(db, people.ayse, bot) is None


def test_a_department_bot_is_used_only_by_that_department(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    bot = _create(client, people.admin, company=True, department="Satış")
    assert _bot(db, people.bora, bot) and not _bot(db, people.ayse, bot)

    unknown = TEXT | {"company": True, "department": "Uzay"}
    reply = client.post(f"/api/bots?user={people.admin}", json=unknown)
    assert (reply.status_code, reply.json()["detail"]) == (422, "Böyle bir departman yok.")


def test_a_shared_document_is_closed_and_deleted_everywhere(
    db: psycopg.Connection, client: TestClient, people: People, folder: Path
) -> None:
    bot = _create(client, people.ayse)
    document = upload(db, folder, "İğne", people.ayse, bot)
    share = {"to": people.bora, "documents": [document]}
    client.post(f"/api/bots/{bot}/share?user={people.ayse}", json=share)
    copy = next(item for item in read_sidebar(db, people.bora).bots if item.shared_by)
    assert copy.documents == ["İğne"]

    (mine,) = _form(client, people.ayse, bot)["documents"]
    (theirs,) = _form(client, people.bora, copy.id)["documents"]
    assert (mine["owned"], mine["managed"], mine["shared_with"], mine["bots"]) == (True, True, 1, 2)
    assert not theirs["owned"] and not theirs["managed"]

    client.post(f"/api/documents/{document}/close?user={people.ayse}")
    assert _form(client, people.bora, copy.id)["documents"] == []
    client.delete(f"/api/documents/{document}?user={people.ayse}")
    assert _form(client, people.ayse, bot)["documents"] == []


def test_a_taken_bot_says_when_the_answer_may_be_in_a_document_left_behind(
    client: TestClient, people: People
) -> None:
    said = []
    for documents in ([people.own], []):
        offer = {"description": "Dikim soruları", "documents": documents}
        client.post(f"/api/bots/{people.bot}/submit?user={people.ayse}", json=offer)
        (waiting,) = client.get(f"/api/marketplace/waiting?user={people.admin}").json()
        listing = f"/api/marketplace/{waiting['listing']['id']}"
        client.post(f"{listing}/approve?user={people.admin}")
        taken = client.post(f"{listing}/take?user={people.bora}").json()["id"]
        asked = {"bot": taken, "question": "zzz qqq"}
        said.append(client.post(f"/api/ask?user={people.bora}", json=asked).json()["answer"])

    assert [answer["kind"] for answer in said] == ["not_found", "not_found"]
    assert [answer["documents_withheld"] for answer in said] == [True, False]


def test_the_waiting_list_is_empty_for_anyone_but_an_admin(
    client: TestClient, people: People
) -> None:
    offer = {"description": "Dikim soruları"}
    client.post(f"/api/bots/{people.bot}/submit?user={people.ayse}", json=offer)

    def waits_for(user: int) -> tuple[int, int]:
        listed = client.get(f"/api/marketplace/waiting?user={user}").json()
        counted = client.get(f"/api/home?user={user}").json()["side"]["waiting"]
        return len(listed), counted

    assert waits_for(people.admin) == (1, 1)
    assert waits_for(people.ayse) == waits_for(people.bora) == (0, 0)


@pytest.mark.parametrize(
    "address", ["/bots/new", "/bots/1/share", "/marketplace", "/marketplace/1"]
)
def test_every_screen_address_opens_the_same_page(client: TestClient, address: str) -> None:
    assert client.get(address).text == client.get("/").text
