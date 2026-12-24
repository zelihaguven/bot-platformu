"""Bütün sayfalarda duran sol sütun: seçili kişi ve kullanabildiği botlar."""

from dataclasses import dataclass

import psycopg
from psycopg.rows import class_row

from bot.marketplace import waiting_listings


@dataclass(frozen=True)
class User:
    id: int
    name: str
    department: str | None
    is_admin: bool


@dataclass(frozen=True)
class Bot:
    id: int
    name: str
    icon: str
    description: str
    audience: str
    """Botu kimlerin kullanabildiği."""
    department: str | None
    """Doluysa şirket botunu yalnız bu departman kullanır."""
    company: bool
    """Şirket botu; değilse kişinin kendi botu."""
    editable: bool
    pinned: bool
    shared_by: str | None
    """Botu paylaşarak gönderen kişinin adı."""
    unopened: bool
    uses_documents: bool
    """Yanlışsa bot genel bilgiyle cevap verir."""
    documents: list[str]
    """Seçili kişinin görebildiği belgeler; göremedikleri sayılmaz ve adları yazılmaz."""


@dataclass(frozen=True)
class Sidebar:
    users: list[User]
    user: User | None
    bots: list[Bot]
    waiting: int
    """Yöneticinin onayını bekleyen marketplace önerisi sayısı; başkasında 0."""


def read_sidebar(db: psycopg.Connection, user_id: int | None) -> Sidebar:
    """Kişi seçilmemişse ilk kişi seçili sayılır."""
    with db.cursor(row_factory=class_row(User)) as cursor:
        users = cursor.execute(
            "SELECT id, name, department, is_admin FROM users ORDER BY id"
        ).fetchall()
    user = next((user for user in users if user.id == user_id), users[0] if users else None)
    if user is None:
        return Sidebar(users, None, [], 0)
    return Sidebar(users, user, _bots(db, user.id), len(waiting_listings(db, user.id)))


def departments(side: Sidebar) -> list[str]:
    return sorted({user.department for user in side.users if user.department})


def set_pinned(db: psycopg.Connection, user_id: int, bot_id: int, pinned: bool) -> None:
    """Sabitleme kişiye özeldir; botun sahibi olmak gerekmez, kullanabilmek yeter."""
    if pinned:
        db.execute(
            "INSERT INTO pinned_bots SELECT %(user)s, id FROM bots "
            "WHERE id = %(bot)s AND id IN (SELECT usable_bots(%(user)s)) ON CONFLICT DO NOTHING",
            {"user": user_id, "bot": bot_id},
        )
    else:
        db.execute("DELETE FROM pinned_bots WHERE user_id = %s AND bot_id = %s", (user_id, bot_id))


def _bots(db: psycopg.Connection, user_id: int) -> list[Bot]:
    with db.cursor(row_factory=class_row(Bot)) as cursor:
        return cursor.execute(
            "SELECT id, name, icon, description, department, owner_id IS NULL AS company, "
            "manages(%(user)s, owner_id) AS editable, "
            "CASE WHEN owner_id IS NULL THEN coalesce(department, 'Şirket') "
            "ELSE coalesce((SELECT name || ' paylaştı' FROM users WHERE id = shared_by), "
            "'Yalnız sen') "
            "END AS audience, "
            "EXISTS (SELECT FROM pinned_bots WHERE bot_id = bots.id AND user_id = %(user)s) "
            "AS pinned, "
            "(SELECT name FROM users WHERE id = shared_by) AS shared_by, unopened, "
            "uses_documents, "
            "ARRAY(SELECT title FROM documents "
            "WHERE id IN (SELECT searchable_documents(%(user)s, bots.id)) ORDER BY title) "
            "AS documents "
            "FROM bots WHERE id IN (SELECT usable_bots(%(user)s)) "
            "ORDER BY pinned DESC, name, id",
            {"user": user_id},
        ).fetchall()
