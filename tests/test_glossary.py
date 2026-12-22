"""Sözlük gerçek PostgreSQL'de denenir; DATABASE_URL boş bir deneme DB'sini göstermeli."""

from pathlib import Path

import psycopg
import pytest

SHARED = Path(__file__).parent.parent / "db" / "shared_glossary.sql"


@pytest.fixture
def filled(db: psycopg.Connection) -> psycopg.Connection:
    db.execute(SHARED.read_text(encoding="utf-8"))
    db.execute("INSERT INTO users (name) VALUES ('A')")
    db.execute(
        "INSERT INTO bots (owner_id, name, instructions) "
        "SELECT id, bot, '' FROM users, unnest(ARRAY['Dikim', 'Öbür']) AS bot"
    )
    return db


def _added(db: psycopg.Connection, question: str, bot: str = "Dikim") -> str:
    row = db.execute(
        "SELECT add_glossary((SELECT id FROM bots WHERE name = %s), %s)", (bot, question)
    ).fetchone()
    assert row is not None
    text: str = row[0]
    assert text.startswith(question)
    return text.removeprefix(question).strip()


@pytest.mark.parametrize(
    ("question", "added"),
    [
        ("Paça ağzı kaç?", "hem leg opening"),
        ("İPLİĞİN adı", "thread yarn"),
        ("hangi renginde", "color"),
        ("beli kaç", "waist"),
        ("bu belge kolay", ""),
        ("KNT-4417 (A+B) ne?", ""),
        ("", ""),
    ],
)
def test_terms_are_recognised_with_their_endings(
    filled: psycopg.Connection, question: str, added: str
) -> None:
    assert _added(filled, question) == added


def test_a_bots_own_term_stays_in_that_bot(filled: psycopg.Connection) -> None:
    filled.execute(
        "INSERT INTO glossary_terms SELECT id, 'C++ (özel)', 'x' FROM bots WHERE name = 'Dikim'"
    )

    assert _added(filled, "c++ (özel) nedir") == "x"
    assert _added(filled, "c++ (özel) nedir", "Öbür") == ""


def test_a_turkish_question_finds_the_english_text(filled: psycopg.Connection) -> None:
    filled.execute(
        "INSERT INTO documents (owner_id, title, language) SELECT id, 'd', 'english' FROM users"
    )
    filled.execute("INSERT INTO bot_documents SELECT b.id, d.id FROM bots b, documents d")
    vector = "[" + ",".join(["1"] * 1024) + "]"
    texts = ["Fabric weight"] * 40 + ["Leg opening at edge"]
    for text in texts:
        filled.execute(
            "INSERT INTO chunks (document_id, content, embedding, terms) "
            "SELECT id, %s, %s, search_terms(language, %s) FROM documents",
            (text, vector, text),
        )

    row = filled.execute(
        "SELECT content FROM search_chunks((SELECT id FROM users), "
        "(SELECT min(id) FROM bots), %s, 'paça ağzı', 2) WHERE content LIKE 'Leg%%'",
        (vector,),
    ).fetchone()
    assert row == ("Leg opening at edge",)
