"""Marketplace: kişi botunu önerir, yönetici onaylar, isteyen kopyasını alır.

İlan, botun önerildiği andaki halidir. Belge izni vermez: ilana bakan da botu alan da yalnız zaten
görebildiği belgeleri görür. Şirket botları ilan istemez, `usable_bots` ile listelenir."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from bot.building import BotText, read_bot
from bot.sharing import rename_copy

DESCRIPTION_LIMIT = 200


class State(StrEnum):
    WAITING = "waiting"
    LISTED = "listed"
    REJECTED = "rejected"


@dataclass(frozen=True)
class Listing:
    id: int
    source_bot_id: int | None
    """Sahibi botunu silmişse None; ilan kalır."""
    name: str
    icon: str
    description: str
    submitter: str
    submitted_at: datetime
    state: State
    rejection: str | None
    mine: bool
    documents: list[str]
    """Yalnız bakan kişinin görebildikleri."""
    documents_withheld: int
    """Göremediği belge sayısı. Adları söylenmez."""


# Yöneticinin incelerken açabildiği belgeler. Öneren, başkasının ona açtığı özel belgeyi de
# seçmiş olabilir: sahibi bunu istemediği için o belge yöneticiye gösterilmez.
_REVIEWED = (
    "FROM documents d JOIN listing_documents ON document_id = d.id "
    "JOIN bot_listings l ON l.id = listing_id "
    "WHERE l.id = %(listing)s AND l.approved_at IS NULL AND l.rejection IS NULL "
    "AND (d.owner_id = l.submitted_by OR d.id IN (SELECT visible_documents(%(admin)s)))"
)


@dataclass(frozen=True)
class ListingDocument:
    id: int
    title: str
    visibility: str
    department: str | None


def listings(db: psycopg.Connection, user_id: int) -> list[Listing]:
    """Yayındaki ilanlar; herkese açıktır."""
    return _read(db, user_id, "l.approved_at IS NOT NULL ORDER BY l.name, l.id")


def read_listing(db: psycopg.Connection, user_id: int, listing_id: int) -> Listing:
    """Yayında olmayan ilanı yalnız öneren ve yönetici açabilir."""
    found = _read(
        db,
        user_id,
        "l.id = %(listing)s AND (l.approved_at IS NOT NULL OR l.submitted_by = %(user)s "
        "OR manages(%(user)s, NULL))",
        listing=listing_id,
    )
    if not found:
        raise PermissionError("Bu ilan yok ya da kaldırılmış")
    return found[0]


def bot_listings(db: psycopg.Connection, user_id: int, bot_id: int) -> list[Listing]:
    """Kişinin kendi botunun ilanları: varsa yayındaki, sonra bekleyen ya da geri çevrilen."""
    return _read(
        db,
        user_id,
        "l.source_bot_id = %(bot)s AND l.submitted_by = %(user)s ORDER BY l.approved_at IS NULL",
        bot=bot_id,
    )


def waiting_listings(db: psycopg.Connection, admin_id: int) -> list[Listing]:
    """Onay bekleyenler, en eskisi önce; yönetici olmayana boş."""
    return _read(
        db,
        admin_id,
        "l.approved_at IS NULL AND l.rejection IS NULL AND manages(%(user)s, NULL) "
        "ORDER BY l.submitted_at, l.id",
    )


def listing_text(db: psycopg.Connection, admin_id: int, listing_id: int) -> BotText:
    """Yöneticinin onayladığı şey: talimat ve sözlük de içinde."""
    _check_admin(db, admin_id)
    row = db.execute(
        "SELECT name, instructions, glossary, icon, description FROM bot_listings WHERE id = %s",
        (listing_id,),
    ).fetchone()
    if row is None:
        raise PermissionError("Bu ilan yok ya da kaldırılmış")
    name, instructions, glossary, icon, description = row
    terms = [(term, equivalent) for term, equivalent in glossary]
    return BotText(name, instructions, terms, icon, description)


def listing_documents(
    db: psycopg.Connection, admin_id: int, listing_id: int
) -> list[ListingDocument]:
    """Bekleyen önerinin belgeleri ve kimlere açık oldukları; önerenin özel belgeleri de içinde.

    Tek tek kişilere verilen izin burada yazmaz, onu yalnız belgenin sahibi görür."""
    _check_admin(db, admin_id)
    with db.cursor(row_factory=class_row(ListingDocument)) as cursor:
        return cursor.execute(
            f"SELECT d.id, d.title, d.visibility, d.department {_REVIEWED} "
            "ORDER BY d.title, d.id".encode(),
            {"listing": listing_id, "admin": admin_id},
        ).fetchall()


def listing_file(
    db: psycopg.Connection, admin_id: int, listing_id: int, document_id: int
) -> tuple[str, bytes]:
    """Önerilen belgenin adı ve kendisi. Öneri sonuçlanınca özel belge yöneticiye yine kapanır."""
    _check_admin(db, admin_id)
    row = db.execute(
        "SELECT name, content FROM document_files WHERE document_id = %(document)s "
        f"AND document_id IN (SELECT d.id {_REVIEWED})".encode(),
        {"listing": listing_id, "admin": admin_id, "document": document_id},
    ).fetchone()
    if row is None:
        raise PermissionError("Bu öneri artık beklemiyor ya da belge sana açık değil")
    return row[0], row[1]


def submit_listing(
    db: psycopg.Connection,
    user_id: int,
    bot_id: int,
    description: str,
    documents: Sequence[int] = (),
) -> int:
    """Botun şimdiki halini onaya yollar. Bekleyen ya da geri çevrilen eski önerisi silinir,
    yayındaki hali onaya kadar kalır. `documents`, öneri ekranında seçilen belgelerdir."""
    description = description.strip()
    if not description or len(description) > DESCRIPTION_LIMIT:
        raise ValueError(f"Açıklama 1 ile {DESCRIPTION_LIMIT} harf arasında olmalı.")
    with db.transaction():
        own = db.execute(
            "SELECT FROM bots WHERE id = %s AND owner_id = %s FOR UPDATE", (bot_id, user_id)
        )
        if own.rowcount == 0:
            raise PermissionError("Bir botu marketplace'e yalnız sahibi koyabilir")
        glossary = [list(term) for term in read_bot(db, user_id, bot_id).glossary]
        db.execute(
            "DELETE FROM bot_listings WHERE source_bot_id = %s AND approved_at IS NULL", (bot_id,)
        )
        row = db.execute(
            "INSERT INTO bot_listings (source_bot_id, submitted_by, name, description, "
            "instructions, icon, glossary, uses_documents) "
            "SELECT id, owner_id, name, %s, instructions, icon, %s, uses_documents "
            "FROM bots WHERE id = %s RETURNING id",
            (description, Jsonb(glossary), bot_id),
        ).fetchone()
        assert row is not None
        listing: int = row[0]
        db.execute(
            "INSERT INTO listing_documents SELECT %s, id FROM documents WHERE id = ANY(%s) "
            "AND id IN (SELECT searchable_documents(%s, %s))",
            (listing, list(documents), user_id, bot_id),
        )
    return listing


def approve_listing(db: psycopg.Connection, admin_id: int, listing_id: int) -> None:
    """Botun yayındaki eski halinin yerine geçer. Yeniden öneri yeni numara aldığı için, incelenen
    hal değiştiyse eski numarayla onay hata verir."""
    with db.transaction():
        source_bot_id = _lock_waiting(db, admin_id, listing_id)
        db.execute(
            "DELETE FROM bot_listings WHERE source_bot_id = %s AND approved_at IS NOT NULL",
            (source_bot_id,),
        )
        db.execute(
            "UPDATE bot_listings SET approved_by = %s, approved_at = now() WHERE id = %s",
            (admin_id, listing_id),
        )


def reject_listing(db: psycopg.Connection, admin_id: int, listing_id: int, reason: str) -> None:
    """Nedeni öneren görür. Botun yayındaki eski hali varsa kalır."""
    if not reason.strip():
        raise ValueError("Neden geri çevrildiğini yaz.")
    with db.transaction():
        _lock_waiting(db, admin_id, listing_id)
        db.execute(
            "UPDATE bot_listings SET rejection = %s WHERE id = %s", (reason.strip(), listing_id)
        )


def remove_listing(db: psycopg.Connection, user_id: int, listing_id: int) -> None:
    """Öneren ya da yönetici kaldırır; alınmış kopyalar kalır."""
    removed = db.execute(
        "DELETE FROM bot_listings WHERE id = %s AND (submitted_by = %s OR manages(%s, NULL))",
        (listing_id, user_id, user_id),
    )
    if removed.rowcount == 0:
        raise PermissionError("İlanı yalnız sahibi ya da yönetici kaldırabilir")


def take_listing(db: psycopg.Connection, user_id: int, listing_id: int) -> int:
    """Yayındaki botun kişiye ait yeni bir kopyasını açar; yalnız görebildiği belgeler bağlanır."""
    with db.transaction():
        row = db.execute(
            "INSERT INTO bots (owner_id, name, description, instructions, icon, uses_documents) "
            "SELECT u.id, l.name, l.description, l.instructions, l.icon, l.uses_documents "
            "FROM bot_listings l JOIN users u ON u.id = %s "
            "WHERE l.id = %s AND l.approved_at IS NOT NULL RETURNING id",
            (user_id, listing_id),
        ).fetchone()
        if row is None:
            raise PermissionError("Bu ilan yok ya da kaldırılmış")
        copy: int = row[0]
        db.execute(
            "INSERT INTO glossary_terms (bot_id, term, equivalent) "
            "SELECT %s, term ->> 0, term ->> 1 "
            "FROM bot_listings, jsonb_array_elements(glossary) AS term WHERE id = %s",
            (copy, listing_id),
        )
        db.execute(
            "INSERT INTO bot_documents SELECT %s, document_id FROM listing_documents "
            "WHERE listing_id = %s AND document_id IN (SELECT visible_documents(%s))",
            (copy, listing_id, user_id),
        )
        db.execute(
            "UPDATE bots SET documents_withheld = EXISTS (SELECT FROM listing_documents "
            "WHERE listing_id = %s AND document_id NOT IN (SELECT visible_documents(%s))) "
            "WHERE id = %s",
            (listing_id, user_id, copy),
        )
        rename_copy(db, user_id, copy)
    return copy


def _check_admin(db: psycopg.Connection, user_id: int) -> None:
    if db.execute("SELECT WHERE manages(%s, NULL)", (user_id,)).rowcount == 0:
        raise PermissionError("Bunu yalnız yönetici yapabilir")


def _lock_waiting(db: psycopg.Connection, admin_id: int, listing_id: int) -> int | None:
    _check_admin(db, admin_id)
    row = db.execute(
        "SELECT source_bot_id FROM bot_listings "
        "WHERE id = %s AND approved_at IS NULL AND rejection IS NULL FOR UPDATE",
        (listing_id,),
    ).fetchone()
    if row is None:
        raise ValueError("Bu öneri artık beklemiyor: geri alınmış, yenilenmiş ya da sonuçlanmış.")
    source_bot_id: int | None = row[0]
    return source_bot_id


def _read(db: psycopg.Connection, user_id: int, which: str, **values: int) -> list[Listing]:
    query = (
        "SELECT l.id, l.source_bot_id, l.name, l.icon, l.description, u.name AS submitter, "
        "l.submitted_at, l.rejection, l.submitted_by = %(user)s AS mine, "
        "CASE WHEN l.approved_at IS NOT NULL THEN 'listed' "
        "WHEN l.rejection IS NOT NULL THEN 'rejected' ELSE 'waiting' END AS state, "
        "ARRAY(SELECT title FROM documents JOIN listing_documents ON document_id = id "
        "WHERE listing_id = l.id AND id IN (SELECT visible_documents(%(user)s)) "
        "ORDER BY title) AS documents, "
        "(SELECT count(*) FROM listing_documents WHERE listing_id = l.id "
        "AND document_id NOT IN (SELECT visible_documents(%(user)s))) AS documents_withheld "
        "FROM bot_listings l JOIN users u ON u.id = l.submitted_by WHERE " + which
    )
    with db.cursor(row_factory=class_row(Listing)) as cursor:
        rows = cursor.execute(query.encode(), {"user": user_id, **values}).fetchall()
    return [replace(row, state=State(row.state)) for row in rows]
