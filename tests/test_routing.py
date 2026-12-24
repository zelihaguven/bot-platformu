"""Ana ekrandaki sorunun botu gerçek PostgreSQL'de aranır."""

from collections.abc import Sequence
from contextlib import nullcontext

import psycopg
import pytest
from fastapi.testclient import TestClient
from people import row_id

from bot.reading import TextLayerReader
from bot.routing import bots_for
from bot.stand_in import StandInModel
from bot.web.app import create_app

NEEDLE = [1.0, *[0.0] * 1023]
METAL = [0.0, 1.0, *[0.0] * 1022]


def embed(texts: Sequence[str], purpose: str) -> list[list[float]]:
    return [NEEDLE if "iğne" in text else METAL for text in texts]


@pytest.fixture
def ayse(db: psycopg.Connection) -> int:
    return _user(db, "Ayşe")


def _user(db: psycopg.Connection, name: str) -> int:
    return row_id(
        db, "INSERT INTO users (name, department) VALUES (%s, 'Dikim') RETURNING id", name
    )


def _bot(db: psycopg.Connection, owner: int, *documents: int) -> int:
    bot = row_id(
        db,
        "INSERT INTO bots (owner_id, name, instructions) VALUES (%s, 'Bot', '') RETURNING id",
        owner,
    )
    for document in documents:
        db.execute("INSERT INTO bot_documents VALUES (%s, %s)", (bot, document))
    return bot


def _document(db: psycopg.Connection, owner: int, text: str, visibility: str = "private") -> int:
    document = row_id(
        db,
        "INSERT INTO documents (owner_id, title, visibility) VALUES (%s, %s, %s) RETURNING id",
        owner,
        text,
        visibility,
    )
    db.execute(
        "INSERT INTO chunks (document_id, content, embedding, terms) "
        "SELECT id, title, %s, search_terms(language, title) FROM documents WHERE id = %s",
        (str(embed([text], "")[0]), document),
    )
    return document


def test_question_goes_to_the_bot_whose_document_fits(db: psycopg.Connection, ayse: int) -> None:
    needle = _bot(db, ayse, _document(db, ayse, "iğne değişimi"))
    metal = _bot(db, ayse, _document(db, ayse, "metal dedektörü"))
    _bot(db, ayse)

    assert bots_for(db, ayse, "iğne ne zaman değişir", embed) == [needle]
    assert bots_for(db, ayse, "metal dedektörü nerede", embed) == [metal]


def test_bots_with_the_same_document_are_both_offered(db: psycopg.Connection, ayse: int) -> None:
    needle = _document(db, ayse, "iğne değişimi")
    first, second = _bot(db, ayse, needle), _bot(db, ayse, needle)
    _bot(db, ayse, _document(db, ayse, "metal dedektörü"))

    assert bots_for(db, ayse, "iğne ne zaman değişir", embed) == [first, second]


def test_at_most_three_bots_are_offered(db: psycopg.Connection, ayse: int) -> None:
    needle = _document(db, ayse, "iğne değişimi")
    bots = [_bot(db, ayse, needle) for _ in range(5)]

    assert bots_for(db, ayse, "iğne", embed) == bots[:3]


def test_bots_and_documents_of_others_change_nothing(db: psycopg.Connection, ayse: int) -> None:
    can = _user(db, "Can")
    hidden = _document(db, can, "iğne değişimi")
    shared = _document(db, can, "iğne bakımı", "company")
    _bot(db, can, hidden, shared)
    # Ayşe'nin botunda göremediği iğne belgesi bağlı: o belge yüzünden bot seçilmez.
    _bot(db, ayse, hidden)
    metal = _bot(db, ayse, _document(db, ayse, "metal dedektörü"))

    assert bots_for(db, ayse, "iğne ne zaman değişir", embed) == [metal]


def test_only_bot_is_used_without_searching(db: psycopg.Connection, ayse: int) -> None:
    def no_search(texts: Sequence[str], purpose: str) -> list[list[float]]:
        raise AssertionError("aranmamalı")

    only = _bot(db, ayse)

    assert bots_for(db, ayse, "iğne", no_search) == [only]


def test_no_bot_when_nothing_can_be_found(db: psycopg.Connection, ayse: int) -> None:
    assert bots_for(db, ayse, "iğne", embed) == []
    _bot(db, ayse)
    _bot(db, ayse)
    assert bots_for(db, ayse, "iğne", embed) == []
    assert bots_for(db, 999, "iğne", embed) == []


def test_page_asks_for_the_bot(db: psycopg.Connection, ayse: int) -> None:
    needle = _bot(db, ayse, _document(db, ayse, "iğne değişimi"))
    _bot(db, ayse, _document(db, ayse, "metal dedektörü"))
    app = create_app(
        lambda: nullcontext(db), embed, StandInModel(), TextLayerReader(), None, test_model=True
    )
    client = TestClient(app, base_url="http://localhost")

    reply = client.post(f"/api/find-bot?user={ayse}", json={"question": "iğne ne zaman değişir"})

    assert reply.json() == {"bots": [needle]}
    assert client.post(f"/api/find-bot?user={ayse}", json={"question": ""}).status_code == 422
