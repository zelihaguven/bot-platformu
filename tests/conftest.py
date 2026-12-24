import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from people import People, make_people
from shared_tika import MODEL

from bot.vision import UNREAD_MARK

SCHEMA = Path(__file__).parent.parent / "db" / "schema.sql"


@pytest.fixture
def db() -> Iterator[psycopg.Connection]:
    """Boş tablolar; DATABASE_URL yoksa test atlanır, sonunda her şey geri alınır."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL yok")
    with psycopg.connect(url) as connection:
        connection.execute("CREATE SCHEMA deneme")
        connection.execute("SET search_path TO deneme, public")
        connection.execute(SCHEMA.read_text(encoding="utf-8"))
        yield connection
        connection.rollback()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def people(db: psycopg.Connection, folder: Path) -> People:
    return make_people(db, folder)


@pytest.fixture(autouse=True)
def blind_model() -> None:
    MODEL.reply, MODEL.asked = UNREAD_MARK, 0
