"""Bütün sayfalarda duran sol sütun: seçili kişi ve kullanabildiği botlar."""

from dataclasses import dataclass

import psycopg
from psycopg.rows import class_row


@dataclass(frozen=True)
class User:
    id: int
    name: str
    department: str | None


@dataclass(frozen=True)
class Bot:
    id: int
    name: str
    owned: bool
    has_documents: bool
    documents: list[str]
    """Seçili kişinin görebildiği belgeler; göremedikleri sayılmaz ve adları yazılmaz."""


@dataclass(frozen=True)
class Sidebar:
    users: list[User]
    user: User | None
    bots: list[Bot]


def read_sidebar(db: psycopg.Connection, user_id: int | None) -> Sidebar:
    """Kişi seçilmemişse ilk kişi seçili sayılır."""
    with db.cursor(row_factory=class_row(User)) as cursor:
        users = cursor.execute("SELECT id, name, department FROM users ORDER BY id").fetchall()
    user = next((user for user in users if user.id == user_id), users[0] if users else None)
    return Sidebar(users, user, _bots(db, user.id) if user else [])


def _bots(db: psycopg.Connection, user_id: int) -> list[Bot]:
    with db.cursor(row_factory=class_row(Bot)) as cursor:
        return cursor.execute(
            "SELECT id, name, owner_id = %(user)s AS owned, "
            "EXISTS (SELECT FROM bot_documents WHERE bot_id = bots.id) AS has_documents, "
            "ARRAY(SELECT title FROM documents "
            "WHERE id IN (SELECT searchable_documents(%(user)s, bots.id)) ORDER BY title) "
            "AS documents "
            "FROM bots WHERE id IN (SELECT usable_bots(%(user)s)) ORDER BY name, id",
            {"user": user_id},
        ).fetchall()
