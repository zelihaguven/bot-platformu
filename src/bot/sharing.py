"""Bot paylaşma: alıcı canlı botu değil, istediği gibi değiştirebileceği bir kopyasını alır.

Belgeler kopyalanmaz. Kopya, kütüphanedeki aynı belgelere ve yalnız alıcının görebildiklerine
bağlanır; belge yenilenince bütün kopyalarda yenilenir."""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import count

import psycopg

from bot.building import read_bot

_NAME_ROOM = 65
"""Kopyanın adı formdaki 80 harf sınırını aşmasın diye asıl addan alınan en uzun parça."""

Titled = tuple[int, str]
"""Belgenin numarası ve adı."""


@dataclass(frozen=True)
class Preview:
    """Belgeler de gitsin denirse ne olacağı. Paylaşım geri alınmaz, onaydan önce gösterilir."""

    going: list[Titled]
    """Paylaşanın kendi belgeleri ve alıcının zaten görebildikleri."""
    staying: list[Titled]
    """Başkasının belgesi: paylaşan görüyor ama alıcıya açamaz."""
    opening: set[int]
    """Gidenlerden alıcının bugün göremedikleri: bu paylaşım onları alıcıya açar."""


def preview_share(
    db: psycopg.Connection, sender_id: int, bot_id: int, recipient_id: int
) -> Preview:
    _check_share(db, sender_id, bot_id, recipient_id)
    rows = db.execute(
        "SELECT id, title, owner_id IS NOT DISTINCT FROM %(sender)s AS own, "
        "id IN (SELECT visible_documents(%(to)s)) AS seen "
        "FROM documents WHERE id IN (SELECT searchable_documents(%(sender)s, %(bot)s)) "
        "ORDER BY title, id",
        {"sender": sender_id, "to": recipient_id, "bot": bot_id},
    ).fetchall()
    return Preview(
        going=[(document, title) for document, title, own, seen in rows if own or seen],
        staying=[(document, title) for document, title, own, seen in rows if not own and not seen],
        opening={document for document, _, own, seen in rows if own and not seen},
    )


def share_bot(
    db: psycopg.Connection,
    sender_id: int,
    bot_id: int,
    recipient_id: int,
    documents: Sequence[int] = (),
) -> int:
    """Kişi kendi botunun kopyasını verir; alıcının kopyasının numarası döner. `documents` onayda
    gösterilen belgelerdir (`Preview.going`): arada eklenen belge haber verilmeden gitmez.
    Alıcı yalnız paylaşanın kendi belgeleri için izin alır."""
    with db.transaction():
        _check_share(db, sender_id, bot_id, recipient_id)
        db.execute(
            "INSERT INTO document_permissions (document_id, user_id) "
            "SELECT id, %s FROM documents WHERE owner_id = %s AND id = ANY(%s) "
            "AND id IN (SELECT document_id FROM bot_documents WHERE bot_id = %s) "
            "ON CONFLICT DO NOTHING",
            (recipient_id, sender_id, list(documents), bot_id),
        )
        copy = _copy(db, bot_id, recipient_id, documents)
        db.execute(
            "UPDATE bots SET shared_by = %s, unopened = true WHERE id = %s", (sender_id, copy)
        )
        return copy


def mark_opened(db: psycopg.Connection, user_id: int | None, bot_id: int | None) -> None:
    """Paylaşılan bot, sahibi açınca yeni görünmez. Kişi ya da bot seçilmemişse bir şey değişmez."""
    db.execute(
        "UPDATE bots SET unopened = false WHERE id = %s AND owner_id = %s AND unopened",
        (bot_id, user_id),
    )


def take_copy(db: psycopg.Connection, user_id: int, bot_id: int) -> int:
    """Kişi, kullanabildiği bir botun kopyasını kendine alır; aslı değişmez."""
    with db.transaction():
        usable = db.execute("SELECT WHERE %s IN (SELECT usable_bots(%s))", (bot_id, user_id))
        if usable.rowcount == 0:
            raise PermissionError("Bu bot yok ya da sana açık değil")
        visible = db.execute("SELECT searchable_documents(%s, %s)", (user_id, bot_id)).fetchall()
        copy = _copy(db, bot_id, user_id, [document for (document,) in visible])
        rename_copy(db, user_id, copy)
        return copy


def delete_bot(db: psycopg.Connection, user_id: int, bot_id: int) -> None:
    """Belgeleri kütüphanede, alınmış kopyaları sahiplerinde kalır."""
    read_bot(db, user_id, bot_id)
    db.execute("DELETE FROM bots WHERE id = %s", (bot_id,))


def close_document(db: psycopg.Connection, user_id: int, document_id: int) -> None:
    """Belge yalnız sahibine kalır: verilen izinler silinir, başkalarının kopyaları da artık ondan
    cevap veremez."""
    with db.transaction():
        closed = db.execute(
            "UPDATE documents SET visibility = 'private', department = NULL "
            "WHERE id = %s AND owner_id = %s",
            (document_id, user_id),
        )
        if closed.rowcount == 0:
            raise PermissionError("Belgeyi yalnız sahibi kapatabilir")
        db.execute("DELETE FROM document_permissions WHERE document_id = %s", (document_id,))


def delete_document(db: psycopg.Connection, user_id: int, document_id: int) -> None:
    """Belge kütüphaneden ve bağlı olduğu bütün botlardan silinir."""
    deleted = db.execute(
        "DELETE FROM documents WHERE id = %s AND manages(%s, owner_id)", (document_id, user_id)
    )
    if deleted.rowcount == 0:
        raise PermissionError("Belgeyi yalnız sahibi, şirket belgesini yönetici silebilir")


def _check_share(db: psycopg.Connection, sender_id: int, bot_id: int, recipient_id: int) -> None:
    if sender_id == recipient_id:
        raise ValueError("Bot kendinle paylaşılamaz.")
    own = db.execute("SELECT FROM bots WHERE id = %s AND owner_id = %s", (bot_id, sender_id))
    if own.rowcount == 0:
        raise PermissionError("Bir botu yalnız sahibi paylaşabilir")
    if db.execute("SELECT FROM users WHERE id = %s", (recipient_id,)).rowcount == 0:
        raise ValueError("Böyle bir kişi yok.")


def rename_copy(db: psycopg.Connection, user_id: int, copy_id: int) -> None:
    """Kişinin listesinde aynı adlı bot varsa kopya başka ad alır; yoksa hangisinin kişinin kendi
    botu olduğu anlaşılmaz."""
    rows = db.execute(
        "SELECT id, name FROM bots WHERE id IN (SELECT usable_bots(%s))", (user_id,)
    ).fetchall()
    names: dict[int, str] = dict(rows)
    name = names.pop(copy_id)
    taken = set(names.values())
    if name not in taken:
        return
    base = f"{name[:_NAME_ROOM]} kopyası"
    name = next(name for n in count(1) if (name := base if n == 1 else f"{base} {n}") not in taken)
    db.execute("UPDATE bots SET name = %s WHERE id = %s", (name, copy_id))


def _copy(db: psycopg.Connection, bot_id: int, owner_id: int, documents: Sequence[int]) -> int:
    """Listedeki belgelerden yalnız kopyanın sahibinin görebildikleri bağlanır."""
    row = db.execute(
        "INSERT INTO bots (owner_id, name, description, instructions, icon, uses_documents) "
        "SELECT %s, name, description, instructions, icon, uses_documents FROM bots "
        "WHERE id = %s RETURNING id",
        (owner_id, bot_id),
    ).fetchone()
    assert row is not None
    copy: int = row[0]
    db.execute(
        "INSERT INTO glossary_terms (bot_id, term, equivalent) "
        "SELECT %s, term, equivalent FROM glossary_terms WHERE bot_id = %s",
        (copy, bot_id),
    )
    db.execute(
        "INSERT INTO bot_documents SELECT %s, id FROM documents WHERE id = ANY(%s) "
        "AND id IN (SELECT searchable_documents(%s, %s))",
        (copy, list(documents), owner_id, bot_id),
    )
    return copy
