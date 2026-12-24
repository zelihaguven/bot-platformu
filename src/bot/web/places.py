"""Eski sayfaların ve JSON uçlarının ortak parçaları."""

from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass

import psycopg

from bot.answering import Source, Unanswered

type Connect = Callable[[], AbstractContextManager[psycopg.Connection]]


@dataclass(frozen=True)
class CitedPlace:
    title: str
    place: str
    page: int | None
    section: str
    sheet_row: int | None
    chunk_id: int
    quotes: list[str]


def cited_places(cited: Iterable[tuple[Source, str]]) -> list[CitedPlace]:
    """Cevabın dayandığı yerler; aynı yer bir kez, bütün alıntılarıyla geçer."""
    places: dict[tuple[int, str], CitedPlace] = {}
    for source, quote in cited:
        place = places.setdefault(
            (source.document_id, source.place),
            CitedPlace(
                source.title,
                source.place,
                source.page,
                source.section,
                source.sheet_row,
                source.chunk_id,
                [],
            ),
        )
        if quote and quote not in place.quotes:
            place.quotes.append(quote)
    return list(places.values())


def unanswered_message(error: Unanswered) -> str:
    if error.no_internet:
        return "İnternet bağlantısı yok. Bağlanınca yeniden sor."
    return "Model servisi cevap vermiyor. Biraz sonra yeniden dene."
