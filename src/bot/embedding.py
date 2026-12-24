"""Metni anlam vektörüne çevirir. Model OpenRouter'dadır, metin yalnız veri saklamayan
sağlayıcıya gider."""

import logging
import os
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

import httpx

from bot.model import ModelUnavailable, OpenRouterClient, read_json, retried

type Purpose = Literal["search_query", "search_document"]
"""Model soruyu ve belgeyi ayrı kodlar; ikisi karıştırılırsa arama kötüleşir."""
type Vector = list[float]
type Embed = Callable[[Sequence[str], Purpose], Sequence[Vector | None]]
"""None: vektör yok, metin yalnız kelimeyle aranır."""

_MODEL = "cohere/embed-5-pro"
"""24 Aralık 2026'da 42 gerçek soruda dört model içinden seçildi. Değişirse eski vektörler
karşılaştırılamaz olur: chunks.embedding boşaltılır, `bot.vectors` yeniden doldurur."""
_DIMENSIONS = 1024
_BATCH_SIZE = 32
_BATCHES_AT_ONCE = 6
_QUESTION_SECONDS = 10.0
_DOCUMENT_SECONDS = 60.0
_log = logging.getLogger(__name__)


def embedder() -> Embed:
    key = os.environ.get("OPENROUTER_API_KEY")
    return CohereEmbedder(OpenRouterClient(httpx.Client(), key)) if key else without_vectors


def without_vectors(texts: Sequence[str], purpose: Purpose) -> Sequence[Vector | None]:
    """Anahtar yokken: belge vektörsüz yazılır, anahtar gelince `bot.vectors` tamamlar."""
    return [None] * len(texts)


def question_vectors(
    embed: Embed, texts: Sequence[str]
) -> tuple[list[str | None], ModelUnavailable | None]:
    """Sorunun veritabanına verilecek vektörleri. Servise ulaşılamazsa hepsi None olur ve soru
    yalnız kelimeyle aranır; neden, hiçbir şey bulunmazsa söylenmek üzere yanında döner."""
    try:
        return [str(vector) if vector else None for vector in embed(texts, "search_query")], None
    except ModelUnavailable as error:
        _log.warning("Soru yalnız kelimeyle aranıyor: %s", error)
        return [None] * len(texts), error


class CohereEmbedder:
    def __init__(self, client: OpenRouterClient) -> None:
        self._client = client

    def __call__(self, texts: Sequence[str], purpose: Purpose) -> list[Vector]:
        if purpose == "search_query":  # Soran kişi beklemesin: yeniden denenmez.
            return self._batch(texts, purpose, _QUESTION_SECONDS)
        batches = [texts[n : n + _BATCH_SIZE] for n in range(0, len(texts), _BATCH_SIZE)]
        with ThreadPoolExecutor(_BATCHES_AT_ONCE) as pool:
            done = pool.map(
                lambda batch: retried(lambda: self._batch(batch, purpose, _DOCUMENT_SECONDS)),
                batches,
            )
            return [vector for vectors in done for vector in vectors]

    def _batch(self, texts: Sequence[str], purpose: Purpose, seconds: float) -> list[Vector]:
        body = {"input": list(texts), "input_type": purpose, "dimensions": _DIMENSIONS}
        rows = read_json(self._client.post("/embeddings", _MODEL, seconds, body)).get("data", [])
        vectors = [row["embedding"] for row in sorted(rows, key=lambda row: row["index"])]
        if [len(vector) for vector in vectors] != [_DIMENSIONS] * len(texts):
            raise ModelUnavailable("Arama modeli beklenen vektörleri döndürmedi")
        return vectors
