"""Marketplace sayfaları; kurallar test_marketplace.py'de."""

import re
from datetime import date, datetime

import psycopg
import pytest
from fastapi.testclient import TestClient
from people import People
from test_building import _client

from bot.building import read_bot
from bot.marketplace import bot_listings, listing_documents, submit_listing, waiting_listings
from bot.reading import TextLayerReader
from bot.web.marketplace import days_ago
from bot.web.sidebar import read_sidebar


@pytest.fixture
def client(db: psycopg.Connection, people: People) -> TestClient:
    return _client(db, TextLayerReader())


def _get(client: TestClient, path: str, user: int) -> str:
    return client.get(path, params={"user": user}).text


def _offer(client: TestClient, people: People, with_documents: str = "true") -> str:
    """Botu ekrandaki formla önerir; gelen sayfayı döndürür."""
    page = f"/marketplace/submit/{people.bot}"
    form = _get(client, page, people.ayse)
    documents = re.findall(r'name="document" value="(\d+)"', form)
    fields = {
        "user": people.ayse,
        "description": "Dikim soruları",
        "document": documents,
        "with_documents": with_documents,
    }
    return client.post(page, data=fields).text


def test_a_bot_goes_from_the_form_through_approval_to_a_copy(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    form = _get(client, f"/marketplace/submit/{people.bot}", people.ayse)
    assert "yalnız sen, kimseye gitmez" in form and "şirketteki herkes" in form
    assert "Dikim departmanı" in form and "checked" not in form

    assert "</a>: onay bekliyor" in _offer(client, people)
    (waiting,) = waiting_listings(db, people.admin)
    page = f"/marketplace/{waiting.id}"
    assert page not in _get(client, "/marketplace", people.bora)

    queue = _get(client, "/marketplace/waiting", people.admin)
    assert "Kısa yaz." in queue and "paça = leg" in queue
    assert client.post(f"{page}/approve", data={"user": people.admin}).status_code == 200
    assert "</a>: yayında" in _get(client, f"/bots/{people.bot}", people.ayse)

    assert page in _get(client, "/marketplace", people.bora)
    offer = _get(client, page, people.bora)
    assert "<li>Şirket</li>" in offer and "<li>Ayşe</li>" not in offer
    assert "yetkin dışında belgeler de var" in offer
    assert "/remove" not in offer and "/remove" in _get(client, page, people.ayse)
    copy = client.post(f"{page}/take", data={"user": people.bora})
    assert "Bu kopya senin" in copy.text

    client.post(f"{page}/remove", data={"user": people.ayse})
    assert page not in _get(client, "/marketplace", people.bora)


def test_a_taken_bot_says_when_the_answer_may_be_in_a_document_left_behind(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    said = {}
    for with_documents in ("true", "false"):
        _offer(client, people, with_documents)
        (waiting,) = waiting_listings(db, people.admin)
        page = f"/marketplace/{waiting.id}"
        client.post(f"{page}/approve", data={"user": people.admin})
        taken = client.post(f"{page}/take", data={"user": people.bora}).url.path
        asked = {"bot": taken.split("/")[-1], "question": "zzz qqq"}
        reply = client.post(f"/api/ask?user={people.bora}", json=asked)
        said[with_documents] = reply.json()["answer"]

    assert {answer["kind"] for answer in said.values()} == {"not_found"}
    assert said["true"]["documents_withheld"] and not said["false"]["documents_withheld"]


def test_a_proposed_or_listed_bot_reaches_nobody_until_they_take_it(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    others = (people.bora, people.can, people.admin)
    before = {user: read_sidebar(db, user).bots for user in others}

    _offer(client, people)
    (waiting,) = waiting_listings(db, people.admin)
    assert {user: read_sidebar(db, user).bots for user in others} == before
    client.post(f"/marketplace/{waiting.id}/approve", data={"user": people.admin})
    _get(client, f"/marketplace/{waiting.id}", people.bora)
    assert {user: read_sidebar(db, user).bots for user in others} == before

    client.post(f"/marketplace/{waiting.id}/take", data={"user": people.bora})
    assert len(read_sidebar(db, people.bora).bots) == len(before[people.bora]) + 1
    assert read_sidebar(db, people.can).bots == before[people.can]


def test_the_reason_reaches_the_owner_and_the_form_keeps_the_description(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    _offer(client, people, with_documents="false")
    (waiting,) = waiting_listings(db, people.admin)
    assert waiting.documents == []

    reject = f"/marketplace/{waiting.id}/reject"
    empty = client.post(reject, data={"user": people.admin, "reason": " "})
    assert empty.status_code == 422 and "Neden geri çevrildiğini yaz." in empty.text
    client.post(reject, data={"user": people.admin, "reason": "Talimat eksik"})

    own = _get(client, f"/bots/{people.bot}", people.ayse)
    assert "alınmadı. Talimat eksik" in own and "Yeniden öner" in own
    assert "Dikim soruları" in _get(client, f"/marketplace/submit/{people.bot}", people.ayse)


def test_an_approval_from_an_outdated_page_is_refused(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    old = submit_listing(db, people.ayse, people.bot, "Eski")
    submit_listing(db, people.ayse, people.bot, "Yeni")

    refused = client.post(f"/marketplace/{old}/approve", data={"user": people.admin})

    assert refused.status_code == 422
    assert "artık beklemiyor" in refused.text and "Yeni" in refused.text
    assert [item.state for item in bot_listings(db, people.ayse, people.bot)] == ["waiting"]


def test_the_queue_and_its_count_are_only_for_admins(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    _offer(client, people)

    refused = client.get("/marketplace/waiting", params={"user": people.ayse})
    assert refused.status_code == 403
    assert "onay bekliyor" not in _get(client, "/marketplace", people.bora)
    assert "1 öneri onay bekliyor" in _get(client, "/marketplace", people.admin)
    assert (
        client.get(f"/marketplace/submit/{people.bot}", params={"user": people.bora}).status_code
        == 403
    )


def test_the_admin_sees_who_can_see_each_document_but_not_the_hidden_ones(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    _offer(client, people)

    def shown() -> list[tuple[str, str]]:
        queue = _get(client, "/marketplace/waiting", people.admin)
        return re.findall(r"<li>(\S+) <span>(.*?)</span></li>", queue)

    assert shown() == [("Şirket", "şirketteki herkes")]

    db.execute("UPDATE users SET department = 'Dikim' WHERE id = %s", (people.admin,))
    db.execute("INSERT INTO document_permissions VALUES (%s, %s)", (people.own, people.admin))
    assert shown() == [
        ("Ayşe", "yalnız izin verilen kişiler"),
        ("Can", "Dikim departmanı"),
        ("Şirket", "şirketteki herkes"),
    ]
    (waiting,) = waiting_listings(db, people.admin)
    with pytest.raises(PermissionError):
        listing_documents(db, people.ayse, waiting.id)


def test_a_company_bot_is_offered_without_a_listing(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    company = next(bot for bot in read_sidebar(db, people.bora).bots if bot.company)
    page = f"/marketplace/company/{company.id}"

    assert page in _get(client, "/marketplace", people.bora)
    assert f'action="/bots/{company.id}/copy"' in _get(client, page, people.bora)
    personal = client.get(f"/marketplace/company/{people.bot}", params={"user": people.ayse})
    assert personal.status_code == 403


def test_saving_the_bot_form_keeps_its_description(
    db: psycopg.Connection, client: TestClient, people: People
) -> None:
    fields = {"name": "Ad", "instructions": "Kısa yaz.", "icon": "leaf", "description": "Ölçüler"}
    page = client.post(f"/bots/{people.bot}", data=fields | {"user": people.ayse})

    assert re.search(r'name="description"[^>]*value="Ölçüler"', page.text)
    assert read_bot(db, people.ayse, people.bot).description == "Ölçüler"


def test_days_are_told_in_words() -> None:
    moment = datetime(2026, 12, 20, 12).astimezone()

    told = [days_ago(moment, date(2026, 12, day)) for day in (20, 21, 25)]

    assert told == ["bugün", "dün", "5 gün önce"]
