"""Eski veritabanı, verisi kalarak yeni kurulanla aynı tablolara gelir."""

from pathlib import Path

import psycopg
import pytest

from bot.update import UPDATES, UpdateFailed, apply_updates, back_up, is_current

ALL = sorted(UPDATES.glob("*.sql"))
_SHAPE = """
    SELECT 'sütun', c.relname, concat_ws(' ', a.attname, format_type(a.atttypid, a.atttypmod),
           a.attnotnull, pg_get_expr(d.adbin, d.adrelid))
    FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
    LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
    WHERE c.relnamespace = current_schema::regnamespace AND c.relkind = 'r'
      AND a.attnum > 0 AND NOT a.attisdropped
    UNION ALL SELECT 'kural', conrelid::regclass::text, pg_get_constraintdef(oid)
    FROM pg_constraint WHERE connamespace = current_schema::regnamespace
    UNION ALL SELECT 'indeks', tablename, replace(indexdef, current_schema || '.', '')
    FROM pg_indexes WHERE schemaname = current_schema
    UNION ALL SELECT 'işlev', proname, pg_get_function_arguments(oid) || prosrc
    FROM pg_proc WHERE pronamespace = current_schema::regnamespace
    UNION ALL SELECT 'tetik', tgrelid::regclass::text, tgname
    FROM pg_trigger t JOIN pg_class c ON c.oid = tgrelid
    WHERE c.relnamespace = current_schema::regnamespace AND NOT tgisinternal
"""


@pytest.fixture
def old(db: psycopg.Connection) -> psycopg.Connection:
    """Güncellenebilen en eski tablolar, içinde belgeli bir şirket botu."""
    db.execute("ALTER EXTENSION vector SET SCHEMA public")
    db.execute("CREATE SCHEMA eski")
    db.execute("SET search_path TO eski, public")
    db.execute(Path(__file__).with_name("oldest_schema.sql").read_bytes())
    db.execute("INSERT INTO users (name) VALUES ('Deneme 1'), ('Deneme 2')")
    db.execute(
        "INSERT INTO bots (owner_id, name, instructions, visibility) "
        "VALUES (1, 'Dikim', 'Kısa yaz.', 'company'), (2, 'Kendi', 'Kısa yaz.', 'private')"
    )
    db.execute(
        "INSERT INTO documents (owner_id, title, language, visibility) "
        "VALUES (1, 'El kitabı', 'turkish', 'company')"
    )
    db.execute("INSERT INTO bot_documents (bot_id, document_id) VALUES (1, 1)")
    return db


def _shape(db: psycopg.Connection) -> list[tuple[str, str, str]]:
    return sorted(db.execute(_SHAPE).fetchall())


def test_a_new_database_needs_no_update(db: psycopg.Connection) -> None:
    assert is_current(db)


@pytest.mark.parametrize("done", range(len(ALL)))
def test_every_older_state_ends_like_a_new_database(old: psycopg.Connection, done: int) -> None:
    for path in ALL[:done]:  # elle uygulanmış olanlar
        old.execute(path.read_bytes())
    assert not is_current(old)

    assert apply_updates(old) == [path.name for path in ALL[done:]]

    assert is_current(old)
    assert old.execute("SELECT name, is_admin FROM users ORDER BY id").fetchall() == [
        ("Deneme 1", False),
        ("Deneme 2", False),
        ("Yönetici", True),
    ]
    assert old.execute(
        "SELECT name, owner_id, uses_documents FROM bots ORDER BY id"
    ).fetchall() == [
        ("Dikim", None, True),
        ("Kendi", 2, False),
    ]
    updated = _shape(old)
    old.execute("SET search_path TO deneme, public")
    assert updated == _shape(old)


def test_a_failing_update_leaves_nothing_behind(old: psycopg.Connection, tmp_path: Path) -> None:
    for path in ALL:
        (tmp_path / path.name).write_bytes(path.read_bytes())
    broken = "-- Uygulandıysa: false\nALTER TABLE yok ADD COLUMN a int;"
    (tmp_path / "999-bozuk.sql").write_text(broken, encoding="utf-8")
    before = _shape(old)

    with pytest.raises(UpdateFailed, match="999-bozuk"):
        apply_updates(old, tmp_path)

    assert _shape(old) == before


def test_a_database_without_our_tables_is_refused(db: psycopg.Connection) -> None:
    db.execute("CREATE SCHEMA bos")
    db.execute("SET search_path TO bos")

    with pytest.raises(UpdateFailed, match="DATABASE_URL"):
        is_current(db)


def test_the_backup_is_written_to_a_folder_with_a_turkish_name(
    db: psycopg.Connection, tmp_path: Path
) -> None:
    backup = back_up(db, tmp_path / "ılgın yedekleri")

    assert backup.read_bytes().startswith(b"PGDMP")
