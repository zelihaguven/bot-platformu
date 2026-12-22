"""Arama gerçek PostgreSQL'de denenir; DATABASE_URL boş bir deneme DB'sini göstermeli."""

import psycopg
import pytest

NEAR, FAR = ("[" + ",".join(["1", second] + ["0"] * 1022) + "]" for second in ("0", "1"))
CHUNKS = [
    ("Company", "english", "Needle size for code P0126 is listed here", FAR),
    ("Company", "english", "Needles must be changed; keep every needle in a box", FAR),
    ("Company", "english", "Fabric rolls are inspected with good light", NEAR),
    ("Company", "english", "Main material is KNT-4417", FAR),
    ("Secret", "english", "Secret P0126 needle note", NEAR),
    ("Türkçe", "turkish", "Hassasiyeti her sabah kontrol edin", FAR),
]


@pytest.fixture
def filled(db: psycopg.Connection) -> psycopg.Connection:
    for name in ("Sahip", "Okur"):
        db.execute("INSERT INTO users (name) VALUES (%s)", (name,))
    owner = "(SELECT id FROM users WHERE name = 'Sahip')"
    db.execute(f"INSERT INTO bots (owner_id, name, instructions) VALUES ({owner}, 'Bot', '')")
    for title, language in dict.fromkeys((title, language) for title, language, *_ in CHUNKS):
        db.execute(
            "INSERT INTO documents (owner_id, title, visibility, language) "
            f"VALUES ({owner}, %s, %s, %s::regconfig)",
            (title, "private" if title == "Secret" else "company", language),
        )
    db.execute("INSERT INTO bot_documents SELECT b.id, d.id FROM bots b, documents d")
    for title, _, content, vector in CHUNKS:
        db.execute(
            "INSERT INTO chunks (document_id, content, embedding, terms) "
            "SELECT id, %s, %s, search_terms(language, %s) FROM documents WHERE title = %s",
            (content, vector, content, title),
        )
    return db


def _words(db: psycopg.Connection, words: str, user: str = "Okur") -> list[str]:
    rows = db.execute(
        "SELECT c.content FROM search_words((SELECT id FROM users WHERE name = %s), "
        "(SELECT id FROM bots), %s, 10) s JOIN chunks c ON c.id = s.chunk_id ORDER BY s.rank",
        (user, words),
    )
    return [content for (content,) in rows]


def test_a_rare_code_outweighs_a_common_word(filled: psycopg.Connection) -> None:
    assert _words(filled, "needle P0126") == [CHUNKS[0][2], CHUNKS[1][2]]


@pytest.mark.parametrize("code", ["KNT-4417", "KNT 4417", "4417"])
def test_a_code_is_found_with_or_without_its_hyphen(filled: psycopg.Connection, code: str) -> None:
    assert _words(filled, code) == [CHUNKS[3][2]]


def test_word_endings_follow_the_language_of_the_document(filled: psycopg.Connection) -> None:
    assert _words(filled, "hassasiyet") == [CHUNKS[5][2]]


def test_word_search_never_returns_a_hidden_document(filled: psycopg.Connection) -> None:
    assert _words(filled, "secret") == []
    assert _words(filled, "secret", "Sahip") == [CHUNKS[4][2]]


def test_unknown_words_and_empty_questions_find_nothing(filled: psycopg.Connection) -> None:
    assert _words(filled, "zzz") == []
    assert _words(filled, "") == []


def test_both_searches_contribute_to_the_result(filled: psycopg.Connection) -> None:
    rows = filled.execute(
        "SELECT content FROM search_chunks((SELECT id FROM users WHERE name = 'Okur'), "
        "(SELECT id FROM bots), %s, 'P0126', 2)",
        (NEAR,),
    )
    assert {content for (content,) in rows} == {CHUNKS[0][2], CHUNKS[2][2]}
