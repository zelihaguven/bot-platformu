"""İzin filtresi gerçek PostgreSQL'de denenir; DATABASE_URL boş bir deneme DB'sini göstermeli."""

import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

SCHEMA = Path(__file__).parent.parent / "db" / "schema.sql"
VECTOR = "[" + ",".join(["1"] * 1024) + "]"
DOCUMENTS = [
    ("A özel", "A", "private", None),
    ("Dikim belgesi", "D", "department", "Dikim"),
    ("Şirket belgesi", "B", "company", None),
    ("Satış belgesi", "B", "department", "Satış"),
]


@pytest.fixture
def db() -> Iterator[psycopg.Connection]:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL yok")
    with psycopg.connect(url) as connection:
        connection.execute("CREATE SCHEMA deneme")
        connection.execute("SET search_path TO deneme, public")
        connection.execute(SCHEMA.read_text(encoding="utf-8"))
        _fill(connection)
        yield connection
        connection.rollback()


def _fill(db: psycopg.Connection) -> None:
    for name, department in (("A", "Dikim"), ("B", "Satış"), ("C", None), ("D", "Dikim")):
        db.execute("INSERT INTO users (name, department) VALUES (%s, %s)", (name, department))
    for name in ("Dikim botu", "Belgesiz bot"):
        db.execute(
            "INSERT INTO bots (owner_id, name, instructions) SELECT id, %s, '' FROM users "
            "WHERE name = 'A'",
            (name,),
        )
    for title, owner, visibility, department in (*DOCUMENTS, ("Bağsız", "A", "company", None)):
        db.execute(
            "INSERT INTO documents (owner_id, title, visibility, department) "
            "SELECT id, %s, %s, %s FROM users WHERE name = %s",
            (title, visibility, department, owner),
        )
    db.execute(
        "INSERT INTO bot_documents SELECT b.id, d.id FROM bots b, documents d "
        "WHERE b.name = 'Dikim botu' AND d.title <> 'Bağsız'"
    )
    db.execute(
        "INSERT INTO chunks (document_id, content, embedding) SELECT id, title, %s FROM documents",
        (VECTOR,),
    )


def _found(db: psycopg.Connection, user: str, bot: str = "Dikim botu") -> set[str]:
    rows = db.execute(
        "SELECT title FROM search_chunks((SELECT id FROM users WHERE name = %s), "
        "(SELECT id FROM bots WHERE name = %s), %s)",
        (user, bot, VECTOR),
    )
    return {title for (title,) in rows}


@pytest.mark.parametrize(
    ("user", "expected"),
    [
        ("A", {"A özel", "Dikim belgesi", "Şirket belgesi"}),
        ("B", {"Şirket belgesi", "Satış belgesi"}),
        ("C", {"Şirket belgesi"}),
        ("tanınmayan", set()),
    ],
)
def test_shared_bot_answers_only_from_documents_the_user_can_see(
    db: psycopg.Connection, user: str, expected: set[str]
) -> None:
    assert _found(db, user) == expected


def test_bot_without_documents_finds_nothing(db: psycopg.Connection) -> None:
    assert _found(db, "A", "Belgesiz bot") == set()


def test_changing_department_closes_the_old_department_documents(db: psycopg.Connection) -> None:
    db.execute("UPDATE users SET department = 'Satış' WHERE name = 'A'")

    assert _found(db, "A") == {"A özel", "Şirket belgesi", "Satış belgesi"}
