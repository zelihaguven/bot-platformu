"""Paylaşma ve kopya alma: kopya ayrı bottur, belge tek kalır, izni olmayan belgeyi göremez."""

from dataclasses import replace
from pathlib import Path

import psycopg
import pytest
from people import TEXT, People, row_id, upload

from bot.building import BotText, bot_documents, create_bot, read_bot, save_bot
from bot.sharing import (
    close_document,
    delete_bot,
    delete_document,
    preview_share,
    share_bot,
    take_copy,
)
from bot.web.document import read_page_image, read_part


def _titles(db: psycopg.Connection, user: int, bot: int) -> list[str]:
    return [document.title for document in bot_documents(db, user, bot)]


def _chunk(db: psycopg.Connection, document: int) -> int:
    return row_id(db, "SELECT min(id) FROM chunks WHERE document_id = %s", document)


def test_the_preview_names_what_goes_and_what_stays(db: psycopg.Connection, people: People) -> None:
    preview = preview_share(db, people.ayse, people.bot, people.bora)

    assert preview.going == [(people.own, "Ayşe"), (people.of_company, "Şirket")]
    assert preview.staying == [(people.of_can, "Can")]
    assert preview.opening == {people.own}

    share_bot(db, people.ayse, people.bot, people.bora, [people.own])
    assert preview_share(db, people.ayse, people.bot, people.bora).opening == set()


def test_the_copy_is_the_recipients_own_and_changes_apart(
    db: psycopg.Connection, people: People
) -> None:
    copy = share_bot(db, people.ayse, people.bot, people.bora, [people.own, people.of_company])

    assert read_bot(db, people.bora, copy) == TEXT
    assert _titles(db, people.bora, copy) == ["Ayşe", "Şirket"]
    save_bot(db, people.bora, copy, BotText("Benim", "Uzun yaz.", [], "drop"))
    assert read_bot(db, people.ayse, people.bot) == TEXT
    with pytest.raises(PermissionError):
        read_bot(db, people.ayse, copy)
    with pytest.raises(PermissionError):
        read_bot(db, people.bora, people.bot)


def test_no_document_goes_unless_it_was_confirmed(db: psycopg.Connection, people: People) -> None:
    copy = share_bot(db, people.ayse, people.bot, people.bora)

    assert _titles(db, people.bora, copy) == []
    assert db.execute("SELECT FROM document_permissions").fetchone() is None
    uses = db.execute("SELECT uses_documents FROM bots WHERE id = %s", (copy,)).fetchone()
    assert uses == (True,), "belgesiz kalan kopya genel bilgi botuna dönmemeli"


def test_someone_elses_document_does_not_go_even_if_asked(
    db: psycopg.Connection, people: People
) -> None:
    copy = share_bot(db, people.ayse, people.bot, people.bora, [people.own, people.of_can])

    linked = db.execute("SELECT document_id FROM bot_documents WHERE bot_id = %s", (copy,))
    assert linked.fetchall() == [(people.own,)]
    assert db.execute("SELECT * FROM document_permissions").fetchall() == [
        (people.own, people.bora)
    ]


def test_an_own_document_outside_the_bot_does_not_go(
    db: psycopg.Connection, people: People, folder: Path
) -> None:
    other = upload(db, folder, "Başka", people.ayse, None)

    share_bot(db, people.ayse, people.bot, people.bora, [other])

    assert db.execute("SELECT FROM document_permissions").fetchone() is None


def test_only_the_owner_shares_and_not_with_oneself(db: psycopg.Connection, people: People) -> None:
    with pytest.raises(PermissionError):
        share_bot(db, people.bora, people.bot, people.can)
    with pytest.raises(ValueError, match="kendinle"):
        share_bot(db, people.ayse, people.bot, people.ayse)
    with pytest.raises(ValueError, match="kişi yok"):
        share_bot(db, people.ayse, people.bot, 0)


def test_anyone_may_copy_a_company_bot_but_only_an_admin_changes_it(
    db: psycopg.Connection, people: People
) -> None:
    company = row_id(db, "SELECT id FROM bots WHERE owner_id IS NULL")

    copy = take_copy(db, people.bora, company)

    name = f"{TEXT.name} kopyası"
    assert read_bot(db, people.bora, copy) == replace(TEXT, name=name)
    second = take_copy(db, people.bora, company)
    assert read_bot(db, people.bora, second).name == f"{name} 2"
    assert _titles(db, people.bora, copy) == ["Şirket"]
    with pytest.raises(PermissionError):
        save_bot(db, people.bora, company, TEXT)
    save_bot(db, people.admin, company, TEXT)
    with pytest.raises(PermissionError):
        create_bot(db, people.bora, TEXT, company=True)
    with pytest.raises(PermissionError):
        take_copy(db, people.bora, people.bot)


def test_a_copy_does_not_link_a_document_its_taker_cannot_see(
    db: psycopg.Connection, people: People, folder: Path
) -> None:
    company = row_id(db, "SELECT id FROM bots WHERE owner_id IS NULL")
    upload(db, folder, "Dikim", people.admin, company, "department", "Dikim")

    copy = take_copy(db, people.bora, company)

    links = db.execute("SELECT document_id FROM bot_documents WHERE bot_id = %s", (copy,))
    assert links.fetchall() == [(people.of_company,)]


def test_a_replaced_document_is_current_in_every_copy(
    db: psycopg.Connection, people: People, folder: Path
) -> None:
    copy = share_bot(db, people.ayse, people.bot, people.bora, [people.own])

    again = upload(db, folder, "Ayşe", people.ayse, people.bot, text="Fabric is kept in a dry room")

    assert again == people.own
    part = read_part(db, people.bora, copy, _chunk(db, people.own), [])
    assert "dry room" in str(part.passages)


def test_another_admin_replaces_the_same_company_document(
    db: psycopg.Connection, people: People, folder: Path
) -> None:
    company = row_id(db, "SELECT id FROM bots WHERE owner_id IS NULL")
    db.execute("UPDATE users SET is_admin = true WHERE id = %s", (people.can,))

    assert upload(db, folder, "Şirket", people.can, company, "company") == people.of_company


def test_a_company_bot_takes_no_private_document(
    db: psycopg.Connection, people: People, folder: Path
) -> None:
    company = row_id(db, "SELECT id FROM bots WHERE owner_id IS NULL")

    with pytest.raises(ValueError, match="Şirket botunun"):
        upload(db, folder, "Gizli", people.admin, company)


@pytest.mark.parametrize("remove", [close_document, delete_document])
def test_a_withdrawn_document_is_gone_from_search_source_and_picture(
    db: psycopg.Connection, people: People, remove: object
) -> None:
    copy = share_bot(db, people.ayse, people.bot, people.bora, [people.own])
    chunk = _chunk(db, people.own)
    found = (
        "SELECT count(*) FROM search_chunks(%s, %s, %s::vector, 'needle') WHERE document_id = %s"
    )
    asked = (people.bora, copy, str([1.0] * 1024), people.own)
    assert row_id(db, found, *asked) > 0
    assert read_page_image(db, people.bora, copy, chunk)

    assert callable(remove)
    remove(db, people.ayse, people.own)

    assert row_id(db, found, *asked) == 0
    assert _titles(db, people.bora, copy) == []
    with pytest.raises(PermissionError):
        read_part(db, people.bora, copy, chunk, [])
    with pytest.raises(PermissionError):
        read_page_image(db, people.bora, copy, chunk)


def test_only_the_owner_or_an_admin_withdraws_a_document(
    db: psycopg.Connection, people: People
) -> None:
    share_bot(db, people.ayse, people.bot, people.bora, [people.own])

    for withdraw in (close_document, delete_document):
        with pytest.raises(PermissionError):
            withdraw(db, people.bora, people.own)
        with pytest.raises(PermissionError):
            withdraw(db, people.ayse, people.of_company)
    delete_document(db, people.admin, people.of_company)


def test_the_owner_sees_how_far_a_document_went(db: psycopg.Connection, people: People) -> None:
    copy = share_bot(db, people.ayse, people.bot, people.bora, [people.own])

    mine = next(d for d in bot_documents(db, people.ayse, people.bot) if d.id == people.own)
    theirs = next(d for d in bot_documents(db, people.bora, copy) if d.id == people.own)

    assert (mine.owned, mine.managed, mine.shared_with, mine.bots) == (True, True, 1, 2)
    assert (theirs.owned, theirs.managed, theirs.shared_with, theirs.bots) == (False, False, 0, 0)


def test_deleting_the_original_keeps_the_copy_and_the_documents(
    db: psycopg.Connection, people: People
) -> None:
    copy = share_bot(db, people.ayse, people.bot, people.bora, [people.own])

    with pytest.raises(PermissionError):
        delete_bot(db, people.bora, people.bot)
    delete_bot(db, people.ayse, people.bot)

    assert _titles(db, people.bora, copy) == ["Ayşe"]


def test_the_admin_sees_every_company_document_but_not_peoples_own(
    db: psycopg.Connection, people: People, folder: Path
) -> None:
    bot = create_bot(db, people.admin, TEXT, company=True, department="Satış")
    of_sales = upload(db, folder, "Satış", people.admin, bot, "department", "Satış")

    def seen(user: int) -> set[int]:
        return {row[0] for row in db.execute("SELECT visible_documents(%s)", (user,))}

    assert seen(people.admin) == {people.of_company, of_sales}  # Yönetici'nin departmanı yok
    assert [document.id for document in bot_documents(db, people.admin, bot)] == [of_sales]
    assert of_sales in seen(people.bora)
    assert of_sales not in seen(people.can)
