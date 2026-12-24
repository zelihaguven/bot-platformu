"""React ekranının JSON uçları gerçek veritabanında, örnek belgelerle."""

import json
from collections.abc import Iterator, Mapping
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from people import People
from test_web import METAL, METAL_SENTENCE, BrokenModel, Says, _client, _id, filled

__all__ = ["filled"]

BOT = {"name": "Kesim", "instructions": "Kısa yaz.", "icon": "leaf"}


def _ask(client: TestClient, user: int, bot: int) -> list[dict[str, Any]]:
    response = client.post(f"/api/ask?user={user}", json={"bot": bot, "question": METAL})
    return [json.loads(line) for line in response.text.splitlines()]


def _home(client: TestClient, user: int) -> Any:
    return client.get(f"/api/home?user={user}").json()


def test_answer_carries_its_places_and_opens_in_the_document(filled: psycopg.Connection) -> None:
    client = _client(filled, Says(METAL_SENTENCE))
    user, bot = _id(filled, "users", "Deneme 1"), _id(filled, "bots", "Dikim botu")
    *_, line = _ask(client, user, bot)
    answer = line["answer"]
    assert line["type"] == "done"
    assert (answer["kind"], answer["text"]) == ("answer", "Hassasiyet 1,0 mm.")
    (place,) = answer["places"]
    assert place["title"] == "Dikim el kitabı" and place["page"]
    body = {"bot": bot, "chunk": place["chunk_id"], "quotes": place["quotes"]}
    part = client.post(f"/api/source?user={user}", json=body).json()
    marked = [p["text"] for passage in part["passages"] for p in passage["pieces"] if p["marked"]]
    assert marked == ["1,0 mm"]


class Typing(Says):
    """Cevabı harf harf yazar."""

    def stream(self, system: str, user: str, schema: Mapping[str, Any]) -> Iterator[str]:
        yield from self.complete(system, user, schema)


def test_answer_is_shown_while_it_is_written(filled: psycopg.Connection) -> None:
    second = {"quote": "1,0 mm", "text": 'Bu "sınır" değişmez.'}
    client = _client(filled, Typing(METAL_SENTENCE, second))
    user, bot = _id(filled, "users", "Deneme 1"), _id(filled, "bots", "Dikim botu")
    *pieces, done = _ask(client, user, bot)
    assert len(pieces) > 10 and {piece["type"] for piece in pieces} == {"text"}
    assert "".join(piece["text"] for piece in pieces) == done["answer"]["text"]


def test_silent_model_still_shows_where_to_look(filled: psycopg.Connection) -> None:
    client = _client(filled, BrokenModel())
    user, bot = _id(filled, "users", "Deneme 1"), _id(filled, "bots", "Dikim botu")
    (line,) = _ask(client, user, bot)
    assert (line["type"], line["code"]) == ("error", "no_service")
    assert line["places"] and "gizli" not in line["detail"]


def test_other_peoples_bot_is_refused_everywhere(db: psycopg.Connection, people: People) -> None:
    client, bot, who = _client(db), people.bot, f"user={people.bora}"
    answers = [
        client.post(f"/api/ask?{who}", json={"bot": bot, "question": "Kaç mm?"}),
        client.get(f"/api/bots/{bot}?{who}"),
        client.put(f"/api/bots/{bot}?{who}", json=BOT),
        client.delete(f"/api/bots/{bot}?{who}"),
        client.post(f"/api/bots/{bot}/copy?{who}"),
        client.post(f"/api/bots/{bot}/share?{who}", json={"to": people.can}),
        client.post(f"/api/bots/{bot}/documents?{who}", json={"documents": [people.of_company]}),
        client.delete(f"/api/bots/{bot}/documents/{people.own}?{who}"),
        client.post(f"/api/documents/{people.own}/close?{who}"),
        client.delete(f"/api/documents/{people.own}?{who}"),
        client.post(f"/api/bots/{bot}/submit?{who}", json={"description": "Dikim"}),
    ]
    assert [answer.status_code for answer in answers] == [403] * len(answers)
    assert {answer.json()["code"] for answer in answers} == {"not_allowed"}


def test_bot_is_built_with_its_own_glossary(db: psycopg.Connection, people: People) -> None:
    client, who = _client(db), f"user={people.bora}"
    terms = [["paça", "leg"], [" paça ", "leg"]]
    bot = client.post(f"/api/bots?{who}", json=BOT | {"glossary": terms}).json()["id"]
    text = client.get(f"/api/bots/{bot}?{who}").json()["text"]
    assert (text["name"], text["glossary"]) == ("Kesim", [["paça", "leg"]])
    changed = BOT | {"instructions": "Uzun yaz."}
    assert client.put(f"/api/bots/{bot}?{who}", json=changed).status_code == 204
    form = client.get(f"/api/bots/{bot}?{who}").json()
    assert [old["instructions"] for old in form["old_instructions"]] == ["Kısa yaz."]
    assert client.delete(f"/api/bots/{bot}?{who}").status_code == 204
    assert bot not in [item["id"] for item in _home(client, people.bora)["side"]["bots"]]


@pytest.mark.parametrize("wrong", [{"name": " "}, {"icon": "yok"}, {"glossary": [["paça", " "]]}])
def test_rule_is_told_in_a_sentence(
    db: psycopg.Connection, people: People, wrong: dict[str, Any]
) -> None:
    response = _client(db).post(f"/api/bots?user={people.bora}", json=BOT | wrong)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


def test_shared_copy_is_new_until_it_is_opened(db: psycopg.Connection, people: People) -> None:
    client, who = _client(db), f"user={people.ayse}"
    preview = client.get(f"/api/bots/{people.bot}/share?{who}&to={people.bora}").json()
    assert preview["opening"] == [people.own]
    going = [document for document, _ in preview["going"]]
    body = {"to": people.bora, "documents": going}
    assert client.post(f"/api/bots/{people.bot}/share?{who}", json=body).status_code == 204
    (bot,) = [bot for bot in _home(client, people.bora)["side"]["bots"] if bot["unopened"]]
    client.get(f"/api/home?user={people.bora}&bot={bot['id']}")
    assert not any(bot["unopened"] for bot in _home(client, people.bora)["side"]["bots"])


def test_listing_goes_from_offer_to_a_copy(db: psycopg.Connection, people: People) -> None:
    client, admin = _client(db), f"user={people.admin}"
    offer = {"description": "Dikim soruları", "documents": [people.of_company]}
    client.post(f"/api/bots/{people.bot}/submit?user={people.ayse}", json=offer)
    (waiting,) = client.get(f"/api/marketplace/waiting?{admin}").json()
    listing = waiting["listing"]["id"]
    assert waiting["text"]["instructions"] == "Kısa yaz."
    document = {"user": people.admin, "listing": listing, "document": people.of_company}
    opened = client.get("/listing-file", params=document)
    assert opened.headers["content-type"] == "application/pdf"
    assert opened.headers["content-disposition"].startswith("inline")
    other_site = client.get(
        "/listing-file", params=document, headers={"sec-fetch-site": "cross-site"}
    )
    assert other_site.status_code == 403
    empty = client.post(f"/api/marketplace/{listing}/reject?{admin}", json={"reason": " "})
    assert empty.status_code == 422
    assert client.post(f"/api/marketplace/{listing}/approve?{admin}").status_code == 204
    assert client.post(f"/api/marketplace/{listing}/approve?{admin}").status_code == 422
    taken = client.post(f"/api/marketplace/{listing}/take?user={people.bora}").json()["id"]
    form = client.get(f"/api/bots/{taken}?user={people.bora}").json()
    assert [document["title"] for document in form["documents"]] == ["Şirket"]


def test_other_sites_cannot_change_anything(db: psycopg.Connection, people: People) -> None:
    response = _client(db).delete(
        f"/api/bots/{people.bot}?user={people.ayse}", headers={"sec-fetch-site": "cross-site"}
    )
    assert response.status_code == 403
