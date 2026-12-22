"""İzin filtresi gerçek PostgreSQL'de denenir; DATABASE_URL boş bir deneme DB'sini göstermeli."""

import psycopg
import pytest

VECTOR = "[" + ",".join(["1"] * 1024) + "]"
DOCUMENTS = [
    ("A özel", "A", "private", None),
    ("Dikim belgesi", "D", "department", "Dikim"),
    ("Şirket belgesi", "B", "company", None),
    ("Satış belgesi", "B", "department", "Satış"),
]


@pytest.fixture(autouse=True)
def _filled(db: psycopg.Connection) -> None:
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
        "INSERT INTO chunks (document_id, content, embedding, terms) "
        "SELECT id, title, %s, search_terms(language, title) FROM documents",
        (VECTOR,),
    )


def _found(db: psycopg.Connection, user: str, bot: str = "Dikim botu") -> set[str]:
    rows = db.execute(
        "SELECT title FROM search_chunks((SELECT id FROM users WHERE name = %s), "
        "(SELECT id FROM bots WHERE name = %s), %s, 'belgesi özel')",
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


def _share(db: psycopg.Connection, owner: str, user: str) -> list[str]:
    rows = db.execute(
        "SELECT left_behind FROM share_bot_documents("
        "(SELECT id FROM users WHERE name = %s), "
        "(SELECT id FROM bots WHERE name = 'Dikim botu'), "
        "(SELECT id FROM users WHERE name = %s))",
        (owner, user),
    )
    return [title for (title,) in rows]


def test_sharing_opens_only_the_owners_documents_and_names_the_rest(
    db: psycopg.Connection,
) -> None:
    assert _share(db, "A", "C") == ["Dikim belgesi", "Satış belgesi"]
    assert _found(db, "C") == {"A özel", "Şirket belgesi"}
    assert _found(db, "B") == {"Şirket belgesi", "Satış belgesi"}


def test_only_the_bot_owner_can_share_its_documents(db: psycopg.Connection) -> None:
    assert _share(db, "B", "C") == []
    assert _found(db, "C") == {"Şirket belgesi"}


def test_removing_a_document_from_the_bot_ends_the_shared_permission(
    db: psycopg.Connection,
) -> None:
    _share(db, "A", "C")
    db.execute(
        "DELETE FROM bot_documents WHERE document_id = "
        "(SELECT id FROM documents WHERE title = 'A özel')"
    )

    row = db.execute(
        "SELECT count(*) FROM visible_documents((SELECT id FROM users WHERE name = 'C')) v "
        "JOIN documents d ON d.id = v WHERE d.title = 'A özel'"
    ).fetchone()
    assert row == (0,)


@pytest.mark.parametrize(
    ("visibility", "department", "users"),
    [
        ("private", None, {"A", "C"}),
        ("department", "Satış", {"A", "B", "C"}),
        ("company", None, {"A", "B", "C", "D"}),
    ],
)
def test_who_can_use_a_bot(
    db: psycopg.Connection, visibility: str, department: str | None, users: set[str]
) -> None:
    _share(db, "A", "C")
    db.execute(
        "UPDATE bots SET visibility = %s, department = %s WHERE name = 'Dikim botu'",
        (visibility, department),
    )

    rows = db.execute(
        "SELECT name FROM users WHERE "
        "(SELECT id FROM bots WHERE name = 'Dikim botu') IN (SELECT usable_bots(users.id))"
    )
    assert {name for (name,) in rows} == users


def test_removing_a_person_from_the_bot_ends_their_document_permission(
    db: psycopg.Connection,
) -> None:
    _share(db, "A", "C")
    db.execute("DELETE FROM bot_users")

    assert _found(db, "C") == {"Şirket belgesi"}
