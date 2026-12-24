"""Arama modeli sahte serviste, vektörsüz arama gerçek veritabanında denenir."""

import json
from collections.abc import Sequence
from typing import Any

import httpx
import psycopg
import pytest
from people import People
from test_web import fake_embed

from bot.answering import Unanswered, answer
from bot.embedding import CohereEmbedder, Purpose, without_vectors
from bot.model import ModelUnavailable, OpenRouterClient
from bot.routing import bots_for
from bot.stand_in import StandInModel
from bot.vectors import fill_vectors

ENDPOINT = {"model_id": "cohere/embed-5-pro", "tag": "cohere", "safety_retention": False}


class Service:
    """Vektörün ilk sayısı metnin uzunluğudur; satırlar ters sırayla döner."""

    def __init__(self, dimensions: int = 1024) -> None:
        self.asked: list[dict[str, Any]] = []
        self.dimensions = dimensions

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": [ENDPOINT]})
        body = json.loads(request.content)
        self.asked.append(body)
        rows = [
            {"index": index, "embedding": [float(len(text))] + [0.0] * (self.dimensions - 1)}
            for index, text in enumerate(body["input"])
        ]
        return httpx.Response(200, json={"data": rows[::-1]})

    def embedder(self) -> CohereEmbedder:
        http = httpx.Client(transport=httpx.MockTransport(self))
        return CohereEmbedder(OpenRouterClient(http, "anahtar"))


def _no_service(texts: Sequence[str], purpose: Purpose) -> list[list[float]]:
    raise ModelUnavailable("servis yok")


def test_every_text_keeps_its_own_vector_across_batches() -> None:
    service = Service()
    texts = ["x" * length for length in range(1, 101)]

    vectors = service.embedder()(texts, "search_document")

    assert [vector[0] for vector in vectors] == list(range(1, 101))
    assert {body["input_type"] for body in service.asked} == {"search_document"}
    assert all(body["provider"]["zdr"] and body["provider"]["only"] for body in service.asked)


def test_vectors_of_another_size_are_refused() -> None:
    with pytest.raises(ModelUnavailable):
        Service(dimensions=1536).embedder()(["iğne"], "search_query")


def test_missing_vectors_are_filled_with_the_text_used_at_upload(
    db: psycopg.Connection, people: People
) -> None:
    uploaded = Service()
    db.execute("UPDATE chunks SET embedding = NULL")

    assert fill_vectors(db, uploaded.embedder()) == 3

    assert db.execute("SELECT count(*) FROM chunks WHERE embedding IS NULL").fetchone() == (0,)
    assert all(
        text.startswith(("Ayşe\n", "Can\n", "Şirket\n")) for text in uploaded.asked[0]["input"]
    )
    assert fill_vectors(db, _no_service) == 0


def test_words_find_the_place_when_there_is_no_vector(
    db: psycopg.Connection, people: People
) -> None:
    db.execute("UPDATE chunks SET embedding = NULL")
    for embed in (without_vectors, _no_service, fake_embed):
        reply = answer(db, people.ayse, people.bot, "needles", embed, StandInModel())
        assert reply.searched


def test_not_found_is_not_said_when_the_meaning_was_not_searched(
    db: psycopg.Connection, people: People
) -> None:
    with pytest.raises(Unanswered):
        answer(db, people.ayse, people.bot, "zzz", _no_service, StandInModel())
    assert bots_for(db, people.ayse, "zzz", _no_service) == []
