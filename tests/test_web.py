"""Ekran gerçek DB'de, örnek belgeler ve deneme modeliyle denenir."""

import json
import re
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from shared_tika import MODEL, TIKA

from bot.demo import load
from bot.drawing import open_page
from bot.ingest import read_again
from bot.model import Model, ModelUnavailable, OpenRouter, OpenRouterClient
from bot.photo import PhotoModel
from bot.stand_in import StandInModel
from bot.voice import Voice
from bot.web.app import create_app

NEEDLE = "İğne kaç saatte bir değiştirilir?"
METAL = "Metal dedektörünün hassasiyeti kaç mm?"
METAL_SENTENCE = {"quote": "1,0 mm", "text": "Hassasiyet 1,0 mm."}
EXAMPLES = Path(__file__).parents[1] / "examples"


class BrokenModel(Model):
    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        raise ModelUnavailable("gizli ayrıntı")


class Says(Model):
    """Verilen cümleleri söyler; "source" her zaman alıntının geçtiği kaynaktır."""

    def __init__(self, *statements: Mapping[str, Any]) -> None:
        self.statements = statements

    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        sources = user.split("\n\n")
        said = [
            {**s, "source": next((n for n, t in enumerate(sources, 1) if s["quote"] in t), 1)}
            for s in self.statements
        ]
        return json.dumps({"kind": "answer", "question": "", "statements": said})


def fake_embed(texts: Sequence[str], purpose: str) -> list[list[float]]:
    return [[1.0] * 1024 for _ in texts]


@pytest.fixture
def filled(db: psycopg.Connection) -> psycopg.Connection:
    load(db, TIKA, fake_embed)
    return db


def _client(
    db: psycopg.Connection,
    model: Model | None = None,
    *,
    voice: Voice | None = None,
    photos: PhotoModel | None = None,
    test_model: bool = True,
) -> TestClient:
    app = create_app(
        lambda: nullcontext(db),
        fake_embed,
        model or StandInModel(),
        voice,
        photos,
        test_model=test_model,
    )
    return TestClient(app, base_url="http://localhost")


def _id(db: psycopg.Connection, table: str, name: str) -> int:
    row = db.execute(f"SELECT id FROM {table} WHERE name = '{name}'".encode()).fetchone()
    assert row is not None
    return int(row[0])


def _post(
    db: psycopg.Connection,
    path: str,
    body: Mapping[str, Any],
    bot: str = "Dikim botu",
    user: str = "Deneme 1",
    model: Model | None = None,
) -> Any:
    body = {"bot": _id(db, "bots", bot), **body}
    return _client(db, model).post(f"/api/{path}?user={_id(db, 'users', user)}", json=body)


def _ask(
    db: psycopg.Connection,
    question: str,
    bot: str = "Dikim botu",
    model: Model | None = None,
    earlier: Mapping[str, Any] | None = None,
) -> Any:
    """Cevabın son satırı: cevap ya da hata."""
    reply = _post(db, "ask", {"question": question, "earlier": earlier}, bot, model=model)
    return json.loads(reply.text.splitlines()[-1])


def _answer(
    db: psycopg.Connection,
    question: str,
    bot: str = "Dikim botu",
    model: Model | None = None,
    earlier: Mapping[str, Any] | None = None,
) -> Any:
    return _ask(db, question, bot, model, earlier)["answer"]


@pytest.mark.parametrize(
    ("question", "text", "place"),
    [
        ("Metal dedektörünün hassasiyeti kaç mm?", "1,0 mm", "sayfa 2"),
        ("M beden bel ölçüsü kaç cm?", "Bel (cm): 78", "Bitmiş ölçü"),
        ("Ara kontrolde kaç parça ölçülür?", "20 parça", "Ara kontrol"),
    ],
    ids=["pdf", "excel", "word"],
)
def test_answer_is_shown_with_its_document_and_place(
    filled: psycopg.Connection, question: str, text: str, place: str
) -> None:
    answer = _answer(filled, question)

    assert answer["kind"] == "answer" and text in answer["text"]
    assert place in [cited["place"] for cited in answer["places"]]


@pytest.mark.parametrize(
    ("question", "bot", "kind", "text"),
    [
        ("Yıllık izin kaç gün?", "Dikim botu", "not_found", "Belgelerde bulamadım."),
        ("Paça ağzı kaç cm?", "Taranmış föy botu", "unreadable", "Okunabilen belge yok."),
        ("Merhaba", "Yazım yardımcısı", "general", ""),
    ],
)
def test_other_kinds_of_answer_show_no_source(
    filled: psycopg.Connection, question: str, bot: str, kind: str, text: str
) -> None:
    answer = _answer(filled, question, bot)

    assert answer["kind"] == kind and text in answer["text"]
    assert answer["places"] == []


def test_clarifying_question_is_answered_in_the_same_turn(filled: psycopg.Connection) -> None:
    asked = _answer(filled, NEEDLE)
    assert (asked["kind"], asked["question"]) == ("clarify", NEEDLE)

    earlier = {"question": NEEDLE, "reply": asked["text"], "clarifying": True}
    assert "24 saatte" in _answer(filled, "el kitabı", earlier=earlier)["text"]
    assert "8 saatte" in _answer(filled, "kalite talimatı", earlier=earlier)["text"]
    assert _answer(filled, "bilmiyorum", earlier=earlier)["understood"]


def test_the_answer_carries_the_question_for_the_next_one(filled: psycopg.Connection) -> None:
    first = _answer(filled, METAL)
    assert first["question"] == METAL

    earlier = {"question": first["question"], "reply": first["text"]}
    follow_up = _answer(filled, "peki neydi?", earlier=earlier)
    assert (follow_up["kind"], follow_up["question"]) == ("answer", f"{METAL} peki neydi?")


def _open_source(
    db: psycopg.Connection, asked: str, bot: str = "Dikim botu", **changes: Any
) -> Any:
    """Cevaptaki ilk kaynağa basılınca açılan parça."""
    place = _answer(db, asked, bot)["places"][0]
    body = {"chunk": place["chunk_id"], "quotes": place["quotes"]}
    return _post(db, "source", body | changes, bot).json()


def _text(part: Any) -> str:
    headings = [passage["heading"] for passage in part["passages"]]
    return "\n".join([*headings, *(piece["text"] for piece in _pieces(part))])


def _pieces(part: Any) -> list[Any]:
    return [piece for passage in part["passages"] for piece in passage["pieces"]]


def _marked(part: Any) -> list[str]:
    return [piece["text"] for piece in _pieces(part) if piece["marked"]]


def _close_documents(db: psycopg.Connection) -> None:
    """Bütün belgeler yalnız ilk kişiye açık kalır."""
    db.execute(
        "UPDATE documents SET visibility = 'private', owner_id = (SELECT min(id) FROM users)"
    )


def test_source_opens_its_page_with_the_sentence_marked(filled: psycopg.Connection) -> None:
    part = _open_source(filled, METAL)

    assert _marked(part) == ["Metal dedektörünün hassasiyeti 1,0 mm olarak ayarlanır."]
    assert "Dedektör her vardiya başında" in _text(part) and "Dikiş payı" not in _text(part)
    assert "Dikiş payı" in _text(_open_source(filled, METAL, chunk=part["next"]))


def test_excel_source_opens_as_a_table_with_the_row_marked(filled: psycopg.Connection) -> None:
    rows = _open_source(filled, "M beden bel ölçüsü kaç cm?")["rows"]

    assert len(rows) == 4 and "Bel (cm)" in rows[0]["names"]
    ((number, values),) = [(row["number"], row["values"]) for row in rows if row["marked"]]
    assert (number, values[:2]) == (None, ["M", "78"])


def test_source_of_a_document_closed_to_the_user_is_refused(filled: psycopg.Connection) -> None:
    (place,) = _answer(filled, METAL)["places"]
    _close_documents(filled)

    body = {"chunk": place["chunk_id"], "quotes": place["quotes"]}
    refused = _post(filled, "source", body, user="Deneme 2")

    assert refused.status_code == 403 and "1,0 mm" not in refused.text


def _page_image(db: psycopg.Connection, chunk: int, user: str = "Deneme 1", **headers: str) -> Any:
    fields = {"user": _id(db, "users", user), "bot": _id(db, "bots", "Dikim botu"), "chunk": chunk}
    return _client(db).get("/page-image", params=fields, headers=headers)


def _drawn(number: int) -> bytes:
    with open_page((EXAMPLES / "Dikim el kitabı.pdf").read_bytes(), number) as page:
        return page.image()


def test_pdf_source_shows_its_page_image_and_keeps_the_text(filled: psycopg.Connection) -> None:
    part = _open_source(filled, METAL)
    assert part["picture"] and _marked(part)

    image = _page_image(filled, part["chunk"])
    assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    assert image.headers["cache-control"] == "no-store"
    assert image.content == _drawn(2) != _drawn(3)
    assert _page_image(filled, part["next"]).content == _drawn(3)


def test_mark_on_the_page_image_returns_with_the_cited_page(filled: psycopg.Connection) -> None:
    first = _open_source(filled, METAL)
    assert first["picture"]["marks"]

    beside = _open_source(filled, METAL, chunk=first["next"], cited=first["cited"])
    back = _open_source(filled, METAL, chunk=beside["previous"], cited=beside["cited"])

    assert beside["picture"]["marks"] == [] and _marked(beside) == []
    assert back["picture"]["marks"] == first["picture"]["marks"]


def test_page_image_of_a_document_closed_to_the_user_is_refused(
    filled: psycopg.Connection,
) -> None:
    chunk = _open_source(filled, METAL)["chunk"]
    _close_documents(filled)

    refused = _page_image(filled, chunk, "Deneme 2")

    assert refused.status_code == 403 and "image" not in refused.headers["content-type"]


def test_page_image_is_not_given_to_other_sites(filled: psycopg.Connection) -> None:
    chunk = _open_source(filled, METAL)["chunk"]

    assert _page_image(filled, chunk, **{"sec-fetch-site": "cross-site"}).status_code == 403


@pytest.mark.parametrize("title", ["Ölçü tablosu", "Kalite talimatı"])
def test_excel_and_word_sources_have_no_page_image(filled: psycopg.Connection, title: str) -> None:
    row = filled.execute(
        "SELECT c.id FROM chunks c JOIN documents d ON d.id = document_id "
        "WHERE d.title = %s ORDER BY c.id DESC LIMIT 1",
        (title,),
    ).fetchone()
    assert row is not None

    assert _post(filled, "source", {"chunk": row[0]}).json()["picture"] is None
    assert _page_image(filled, row[0]).status_code == 403


class FakeVoice:
    def __init__(self) -> None:
        self.heard: list[tuple[bytes, str, str]] = []

    def transcribe(self, audio: bytes, audio_format: str, language: str) -> str:
        self.heard.append((audio, audio_format, language))
        return "Metal dedektörünün hassasiyeti kaç mm?"

    def speak(self, text: str) -> bytes:
        return text.encode()


class BrokenVoice(FakeVoice):
    def speak(self, text: str) -> bytes:
        raise ModelUnavailable("gizli ayrıntı")


def test_answer_carries_the_sentences_to_read_aloud(filled: psycopg.Connection) -> None:
    answer = _answer(filled, METAL)

    assert [sentence["unconfirmed"] for sentence in answer["sentences"]] == [False]
    assert answer["speech"] == [
        "Metal dedektörünün hassasiyeti bir virgül sıfır milimetre olarak ayarlanır."
    ]


def _read_the_scan(db: psycopg.Connection, header: list[str], rows: list[list[str]]) -> None:
    lines = [header, ["---"] * len(header), *rows]
    MODEL.reply = "\n".join(f"| {' | '.join(line)} |" for line in lines)
    row = db.execute("SELECT id FROM documents WHERE title = 'Taranmış föy'").fetchone()
    assert row is not None
    read_again(db, row[0], TIKA, fake_embed)


@pytest.mark.parametrize(("hip", "doubtful"), [("50", False), ("(okunamadı)", True)])
def test_a_scan_is_warned_about_only_where_something_could_not_be_read(
    filled: psycopg.Connection, hip: str, doubtful: bool
) -> None:
    _read_the_scan(filled, ["Olcu", "M", "L"], [["Bel (cm)", "42", hip]])

    answer = _answer(filled, "M beden bel kaç cm?", "Taranmış föy botu")

    assert answer["kind"] == "answer" and "42" in answer["text"]
    assert [(s["unconfirmed"], s["from_picture"]) for s in answer["sentences"]] == [
        (doubtful, True)
    ]
    assert answer["speech"] == ["Değer ekranda gösteriliyor."]


def test_the_cited_row_of_a_scan_is_marked_on_the_page(filled: psycopg.Connection) -> None:
    rows = [["100", "250", "Bel (cm)", "42"], ["250", "300", "Kalça (cm)", "50"]]
    _read_the_scan(filled, ["@üst", "@alt", "Olcu", "M"], rows)

    answer = _answer(filled, "M beden bel kaç cm?", "Taranmış föy botu")
    (place,) = answer["places"]
    asked = {"chunk": place["chunk_id"], "cited": place["chunk_id"], "quotes": place["quotes"]}
    part = _post(filled, "source", asked, bot="Taranmış föy botu").json()

    assert "100" not in str(part["passages"]) and "@" not in str(part["passages"])
    assert part["picture"]["marks"] == [pytest.approx([0, 0.1, 1, 0.15])]


def test_recording_becomes_text_without_touching_the_disk(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("ses diske yazıldı")

    monkeypatch.setattr("tempfile.SpooledTemporaryFile", refuse)
    voice = FakeVoice()
    recording = b"x" * 2_000_000

    reply = _client(db, voice=voice).post(
        "/transcribe?language=en",
        content=recording,
        headers={"content-type": "audio/webm;codecs=opus"},
    )

    assert reply.json() == {"text": "Metal dedektörünün hassasiyeti kaç mm?"}
    assert voice.heard == [(recording, "webm", "en")]


@pytest.mark.parametrize(
    ("size", "kind", "status"), [(6_000_000, "audio/webm", 413), (1, "text/plain", 415)]
)
def test_unusable_recording_is_refused(
    db: psycopg.Connection, size: int, kind: str, status: int
) -> None:
    client = _client(db, voice=FakeVoice())
    reply = client.post("/transcribe", content=b"x" * size, headers={"content-type": kind})
    assert reply.status_code == status


def test_sentence_is_spoken_and_a_failure_hides_its_detail(db: psycopg.Connection) -> None:
    spoken = _client(db, voice=FakeVoice()).post("/speak", data={"text": "Bel"})
    failed = _client(db, voice=BrokenVoice()).post("/speak", data={"text": "Bel"})

    assert spoken.content == b"Bel" and spoken.headers["content-type"] == "audio/mpeg"
    assert failed.status_code == 503 and "gizli" not in failed.text


def _options(client: TestClient) -> Any:
    return client.get("/api/home").json()["options"]


def test_voice_is_off_without_a_service(filled: psycopg.Connection) -> None:
    assert not _options(_client(filled))["has_voice"]
    assert _options(_client(filled, voice=FakeVoice()))["has_voice"]


class FakePhotos:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.seen: list[bytes] = []

    def read_photo(self, system: str, jpeg: bytes, schema: Mapping[str, Any]) -> str:
        self.seen.append(jpeg)
        return self.reply


JPEG = b"\xff\xd8\xff\xe0 foto"


def test_the_writing_on_a_photo_comes_back_as_text(db: psycopg.Connection) -> None:
    photos = FakePhotos('{"text": " HATA E-07 "}')

    reply = _client(db, photos=photos).post("/read-photo", content=JPEG)

    assert reply.json() == {"text": "HATA E-07"} and photos.seen == [JPEG]


@pytest.mark.parametrize(
    ("photo", "status"), [(b"\x89PNG", 415), (b"", 415), (JPEG + b"x" * 5_000_000, 413)]
)
def test_unusable_photo_never_reaches_the_model(
    db: psycopg.Connection, photo: bytes, status: int
) -> None:
    photos = FakePhotos("{}")
    assert _client(db, photos=photos).post("/read-photo", content=photo).status_code == status
    assert photos.seen == []


def test_photo_failure_is_told_and_the_button_is_off_without_a_model(
    filled: psycopg.Connection,
) -> None:
    broken = _client(filled, photos=FakePhotos("bozuk"))
    assert broken.post("/read-photo", content=JPEG).status_code == 503

    assert not _options(_client(filled))["has_photos"] and _options(broken)["has_photos"]
    assert _client(filled).post("/read-photo", content=JPEG).status_code == 404


def _home(db: psycopg.Connection, user: str) -> Any:
    return _client(db).get("/api/home", params={"user": _id(db, "users", user)}).json()


def test_only_bots_open_to_the_chosen_user_are_listed(filled: psycopg.Connection) -> None:
    def names(user: str) -> list[str]:
        return [bot["name"] for bot in _home(filled, user)["side"]["bots"]]

    assert "Taranmış föy botu" in names("Deneme 1")
    assert "Taranmış föy botu" not in names("Deneme 2")
    refused = _post(filled, "ask", {"question": "Paça ağzı?"}, "Taranmış föy botu", "Deneme 2")
    assert refused.status_code == 403 and "sana açık değil" in refused.json()["detail"]


def test_documents_closed_to_the_user_are_not_named(filled: psycopg.Connection) -> None:
    filled.execute(
        "UPDATE documents SET visibility = 'private', "
        "owner_id = (SELECT min(id) FROM users) WHERE title = 'Ölçü tablosu'"
    )

    home = json.dumps(_home(filled, "Deneme 2"), ensure_ascii=False)

    assert "Kalite talimatı" in home and "Ölçü tablosu" not in home


def test_test_model_is_announced_only_when_it_is_used(filled: psycopg.Connection) -> None:
    assert _options(_client(filled))["test_model"]
    assert not _options(_client(filled, test_model=False))["test_model"]


def test_found_places_open_when_the_model_cannot_answer(filled: psycopg.Connection) -> None:
    places = _ask(filled, NEEDLE, model=BrokenModel())["places"]
    assert 1 <= len(places) <= 3
    opened = _post(filled, "source", {"chunk": places[0]["chunk_id"]})
    assert opened.status_code == 200

    assert _ask(filled, NEEDLE, "Yazım yardımcısı", BrokenModel())["places"] == []


def test_a_code_missing_from_the_source_is_told(filled: psycopg.Connection) -> None:
    answer = _answer(filled, f"KX-450 {METAL}", model=Says(METAL_SENTENCE))

    assert answer["absent_codes"] == ["KX-450"]
    assert "ekrandan kontrol et" in " ".join(answer["speech"])


def test_missing_internet_is_told_apart_from_a_failing_service(
    filled: psycopg.Connection,
) -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("adres bulunamadı")

    http = httpx.Client(transport=httpx.MockTransport(unreachable))
    told = _ask(filled, NEEDLE, model=OpenRouter(OpenRouterClient(http, "anahtar"), "m"))

    assert told["code"] == "no_internet" and "İnternet bağlantısı yok" in told["detail"]


def test_empty_database_opens_and_other_hosts_are_refused(db: psycopg.Connection) -> None:
    client = _client(db)

    assert client.get("/api/home").json()["side"]["users"] == []
    assert client.get("/", headers={"host": "baska-site.example"}).status_code == 400


def test_page_and_the_files_it_names_are_served(db: psycopg.Connection) -> None:
    client = _client(db)

    page = client.get("/")
    named = re.findall(r'(?:src|href)="(/[^"]+)"', page.text)

    assert page.headers["cache-control"] == "no-cache"
    assert any(address.startswith("/assets/") for address in named)
    assert {client.get(address).status_code for address in named} == {200}
