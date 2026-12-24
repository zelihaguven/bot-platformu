"""Ekranı bu bilgisayarda açar: python -m bot.web"""

import argparse
import logging
import os
import signal
import sys
import threading

import httpx
import psycopg
import uvicorn

from bot.ask import DEFAULT_MODEL
from bot.embedding import CohereEmbedder, Embed, without_vectors
from bot.model import Model, ModelUnavailable, OpenRouter, OpenRouterClient
from bot.stand_in import StandInModel
from bot.tika import tika_server
from bot.uploads import keep_reading
from bot.vectors import fill_vectors
from bot.vision import page_model
from bot.voice import OpenRouterVoice
from bot.web.app import HOST, create_app

_log = logging.getLogger(__name__)


def _complete(url: str, embed: Embed) -> None:
    """Arama modeli değiştiyse ya da belge anahtarsız yüklendiyse vektörler arkada tamamlanır;
    ekran o sırada kelime aramasıyla çalışır."""
    with psycopg.connect(url, autocommit=True) as db:
        try:
            fill_vectors(db, embed)
        except ModelUnavailable as error:
            _log.warning("Arama vektörleri tamamlanamadı, açılışta yeniden denenir: %s", error)


def main() -> None:
    parser = argparse.ArgumentParser(description="Soru sorma ekranını bu bilgisayarda açar")
    parser.add_argument("--host", default=HOST, help="kapta 0.0.0.0; giriş olmadan ağa açılmaz")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    options = parser.parse_args()

    url = os.environ["DATABASE_URL"]
    key = os.environ.get("OPENROUTER_API_KEY")
    with httpx.Client() as http:
        model: Model = StandInModel()
        embed: Embed = without_vectors
        voice = photos = None
        if key:
            client = OpenRouterClient(http, key)
            model = photos = OpenRouter(client, options.model)
            voice = OpenRouterVoice(client)
            embed = CohereEmbedder(client)
            threading.Thread(target=_complete, args=(url, embed), daemon=True).start()
        tika = tika_server(page_model())
        threading.Thread(target=keep_reading, args=(url, tika, embed), daemon=True).start()
        app = create_app(
            lambda: psycopg.connect(url),
            embed,
            model,
            voice,
            photos,
            test_model=not key,
        )
        # Belge okuyucu da kapansın: sinyalle ölen program çıkış işlerini yapmaz.
        signal.signal(signal.SIGTERM, lambda *_: sys.exit())
        uvicorn.run(app, host=options.host, port=options.port)


if __name__ == "__main__":
    main()
