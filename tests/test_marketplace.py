"""Marketplace: ilan önerildiği haliyle kalır, onaysız görünmez ve kimseye belge izni vermez."""

from dataclasses import replace

import psycopg
import pytest
from people import TEXT, People

from bot.building import bot_documents, read_bot, save_bot
from bot.marketplace import (
    State,
    approve_listing,
    bot_listings,
    listing_documents,
    listing_file,
    listing_text,
    listings,
    read_listing,
    reject_listing,
    remove_listing,
    submit_listing,
    take_listing,
    waiting_listings,
)
from bot.sharing import close_document, delete_bot


def _submit(db: psycopg.Connection, people: People) -> int:
    documents = [people.own, people.of_can, people.of_company]
    return submit_listing(db, people.ayse, people.bot, "Dikim soruları", documents)


def _list(db: psycopg.Connection, people: People) -> int:
    listing = _submit(db, people)
    approve_listing(db, people.admin, listing)
    return listing


def test_a_bot_is_listed_only_after_an_admin_approves(
    db: psycopg.Connection, people: People
) -> None:
    listing = _submit(db, people)

    assert listings(db, people.bora) == []
    for attempt in (read_listing, take_listing, approve_listing, listing_text, remove_listing):
        with pytest.raises(PermissionError):
            attempt(db, people.bora, listing)
    assert waiting_listings(db, people.bora) == []
    assert [item.id for item in waiting_listings(db, people.admin)] == [listing]
    assert listing_text(db, people.admin, listing) == replace(TEXT, description="Dikim soruları")

    approve_listing(db, people.admin, listing)

    (seen,) = listings(db, people.bora)
    assert (seen.name, seen.submitter, seen.state) == ("Dikim botu", "Ayşe", State.LISTED)
    assert waiting_listings(db, people.admin) == []


def test_each_person_sees_and_gets_only_documents_already_open_to_them(
    db: psycopg.Connection, people: People
) -> None:
    listing = _list(db, people)

    seen = {
        user: read_listing(db, user, listing).documents
        for user in (people.ayse, people.can, people.bora)
    }
    assert seen == {
        people.ayse: ["Ayşe", "Can", "Şirket"],
        people.can: ["Can", "Şirket"],
        people.bora: ["Şirket"],
    }
    assert read_listing(db, people.bora, listing).documents_withheld == 2
    assert read_listing(db, people.ayse, listing).documents_withheld == 0
    copy = take_listing(db, people.bora, listing)
    links = db.execute("SELECT document_id FROM bot_documents WHERE bot_id = %s", (copy,))
    assert links.fetchall() == [(people.of_company,)]
    assert db.execute("SELECT FROM document_permissions").fetchone() is None


def test_the_admin_reviews_private_documents_only_while_the_submission_waits(
    db: psycopg.Connection, people: People
) -> None:
    listing = _submit(db, people)

    def titles() -> list[str]:
        return [document.title for document in listing_documents(db, people.admin, listing)]

    # Can'ın belgesini Can değil Ayşe önerdi, yönetici onu zaten göremiyordu.
    assert titles() == ["Ayşe", "Şirket"]
    name, content = listing_file(db, people.admin, listing, people.own)
    assert name == "Ayşe.pdf" and content.startswith(b"%PDF")
    for person, document in ((people.bora, people.own), (people.admin, people.of_can)):
        with pytest.raises(PermissionError):
            listing_file(db, person, listing, document)

    approve_listing(db, people.admin, listing)

    assert titles() == []
    with pytest.raises(PermissionError):
        listing_file(db, people.admin, listing, people.own)


def test_a_document_the_submitter_did_not_choose_or_cannot_see_is_left_out(
    db: psycopg.Connection, people: People
) -> None:
    close_document(db, people.can, people.of_can)

    listing = submit_listing(db, people.ayse, people.bot, "x", [people.of_can, people.own])

    linked = db.execute(
        "SELECT document_id FROM listing_documents WHERE listing_id = %s", (listing,)
    )
    assert linked.fetchall() == [(people.own,)]


def test_a_bot_taken_without_documents_does_not_turn_to_general_knowledge(
    db: psycopg.Connection, people: People
) -> None:
    listing = submit_listing(db, people.ayse, people.bot, "x")
    approve_listing(db, people.admin, listing)

    copy = take_listing(db, people.bora, listing)

    assert bot_documents(db, people.bora, copy) == []
    row = db.execute("SELECT uses_documents, owner_id FROM bots WHERE id = %s", (copy,)).fetchone()
    assert row == (True, people.bora)


def test_the_approved_version_stays_until_the_new_one_is_approved(
    db: psycopg.Connection, people: People
) -> None:
    first = _list(db, people)
    save_bot(db, people.ayse, people.bot, replace(TEXT, instructions="Uzun yaz.", glossary=[]))

    second = _submit(db, people)

    states = [(item.id, item.state) for item in bot_listings(db, people.ayse, people.bot)]
    assert states == [(first, State.LISTED), (second, State.WAITING)]
    taken = read_bot(db, people.bora, take_listing(db, people.bora, first))
    assert (taken.instructions, taken.glossary) == (TEXT.instructions, TEXT.glossary)

    approve_listing(db, people.admin, second)

    assert [item.id for item in listings(db, people.bora)] == [second]
    taken = read_bot(db, people.can, take_listing(db, people.can, second))
    assert (taken.instructions, taken.glossary) == ("Uzun yaz.", [])


def test_an_approval_does_not_reach_a_version_the_admin_has_not_seen(
    db: psycopg.Connection, people: People
) -> None:
    seen = _submit(db, people)
    save_bot(db, people.ayse, people.bot, replace(TEXT, instructions="Başka."))
    _submit(db, people)

    with pytest.raises(ValueError, match="artık beklemiyor"):
        approve_listing(db, people.admin, seen)

    assert listings(db, people.bora) == []


def test_a_rejection_tells_the_owner_why_and_can_be_submitted_again(
    db: psycopg.Connection, people: People
) -> None:
    listing = _submit(db, people)
    with pytest.raises(ValueError, match="Neden"):
        reject_listing(db, people.admin, listing, " ")
    with pytest.raises(PermissionError):
        reject_listing(db, people.ayse, listing, "x")

    reject_listing(db, people.admin, listing, "Talimat çok kısa.")

    (mine,) = bot_listings(db, people.ayse, people.bot)
    assert (mine.state, mine.rejection) == (State.REJECTED, "Talimat çok kısa.")
    with pytest.raises(ValueError, match="artık beklemiyor"):
        approve_listing(db, people.admin, listing)
    _submit(db, people)
    (mine,) = bot_listings(db, people.ayse, people.bot)
    assert mine.state is State.WAITING


@pytest.mark.parametrize("remover", ["ayse", "admin"])
def test_a_removed_listing_leaves_the_taken_copies(
    db: psycopg.Connection, people: People, remover: str
) -> None:
    listing = _list(db, people)
    copy = take_listing(db, people.bora, listing)

    remove_listing(db, getattr(people, remover), listing)

    assert listings(db, people.bora) == []
    assert read_bot(db, people.bora, copy).name == "Dikim botu kopyası"


def test_deleting_the_bot_keeps_its_listing(db: psycopg.Connection, people: People) -> None:
    listing = _list(db, people)

    delete_bot(db, people.ayse, people.bot)

    seen = read_listing(db, people.ayse, listing)
    assert (seen.source_bot_id, seen.mine) == (None, True)


def test_only_the_owner_submits_and_with_a_description(
    db: psycopg.Connection, people: People
) -> None:
    company = db.execute("SELECT id FROM bots WHERE owner_id IS NULL").fetchone()
    assert company is not None
    for user, bot in ((people.bora, people.bot), (people.admin, company[0])):
        with pytest.raises(PermissionError):
            submit_listing(db, user, bot, "x")
    for description in (" ", "x" * 201):
        with pytest.raises(ValueError, match="Açıklama"):
            submit_listing(db, people.ayse, people.bot, description)
