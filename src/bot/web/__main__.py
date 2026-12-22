"""Ekranı bu bilgisayarda açar: python -m bot.web"""

import argparse
import os

import httpx
import psycopg
import uvicorn

from bot.ask import DEFAULT_MODEL
from bot.embedding import BgeM3
from bot.model import Model, OpenRouter
from bot.reading import TextLayerReader
from bot.stand_in import StandInModel
from bot.web.app import HOST, create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Soru sorma ekranını bu bilgisayarda açar")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    options = parser.parse_args()

    url = os.environ["DATABASE_URL"]
    key = os.environ.get("OPENROUTER_API_KEY")
    with httpx.Client() as http:
        model: Model = OpenRouter(http, key, options.model) if key else StandInModel()
        app = create_app(
            lambda: psycopg.connect(url), BgeM3(), model, TextLayerReader(), test_model=not key
        )
        uvicorn.run(app, host=HOST, port=options.port)


if __name__ == "__main__":
    main()
