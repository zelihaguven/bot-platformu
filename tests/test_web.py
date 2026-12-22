"""Ekran gerçek DB'de, örnek belgeler ve deneme modeliyle denenir."""

import json
import re
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from html import unescape
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from test_vision import ScriptedEyes

from bot.demo import load
from bot.ingest import read_again
from bot.model import Model, ModelUnavailable, OpenRouter, OpenRouterClient
from bot.photo import PhotoModel
from bot.reading import TextLayerReader, open_page
from bot.stand_in import StandInModel
from bot.vision import VisionReader
from bot.voice import Voice
from bot.web.app import create_app

NEEDLE = "İğne kaç saatte bir değiştirilir?"
METAL = "Metal dedektörünün hassasiyeti kaç mm?"
METAL_SENTENCE = {"quote": "1,0 mm", "text": "Hassasiyet 1,0 mm."}
EXAMPLES = Path(__file__).parents[1] / "examples"


class Reply(NamedTuple):
    status_code: int
    text: str


class BrokenModel:
    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        raise ModelUnavailable("gizli ayrıntı")


class Says:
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


def fake_embed(texts: Sequence[str]) -> list[list[float]]:
    return [[1.0] * 1024 for _ in texts]


@pytest.fixture
def filled(db: psycopg.Connection) -> psycopg.Connection:
    load(db, fake_embed)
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
        TextLayerReader(),
        voice,
        photos,
        test_model=test_model,
    )
    return TestClient(app, base_url="http://localhost")


def _id(db: psycopg.Connection, table: str, name: str) -> int:
    row = db.execute(f"SELECT id FROM {table} WHERE name = '{name}'".encode()).fetchone()
    assert row is not None
    return int(row[0])


def _ask(
    db: psycopg.Connection,
    question: str,
    bot: str = "Dikim botu",
    user: str = "Deneme 1",
    model: Model | None = None,
    earlier: Mapping[str, str] | None = None,
) -> Reply:
    ids = {"user": str(_id(db, "users", user)), "bot": str(_id(db, "bots", bot))}
    fields = ids | {"question": question} | dict(earlier or {})
    response = _client(db, model).post("/ask", data=fields)
    return Reply(response.status_code, response.text)


@pytest.mark.parametrize(
    ("question", "text", "place"),
    [
        ("Metal dedektörünün hassasiyeti kaç mm?", "1,0 mm", "sayfa 2"),
        ("M beden bel ölçüsü kaç cm?", "Bel (cm): 78", "Bitmiş ölçü sayfası, satır 3"),
        ("Ara kontrolde kaç parça ölçülür?", "20 parça", "Ara kontrol"),
    ],
    ids=["pdf", "excel", "word"],
)
def test_answer_is_shown_with_its_document_and_place(
    filled: psycopg.Connection, question: str, text: str, place: str
) -> None:
    html = _ask(filled, question).text

    assert "is-answer" in html and text in html
    assert f'<span class="place">{place}</span>' in html


@pytest.mark.parametrize(
    ("question", "bot", "kind", "text"),
    [
        ("Yıllık izin kaç gün?", "Dikim botu", "is-not_found", "Belgelerde bulamadım."),
        ("Paça ağzı kaç cm?", "Taranmış föy botu", "is-unreadable", "Okunabilen belge yok."),
        ("Merhaba", "Yazım yardımcısı", "is-general", "Genel bilgi"),
    ],
)
def test_other_kinds_of_answer_show_no_source(
    filled: psycopg.Connection, question: str, bot: str, kind: str, text: str
) -> None:
    html = _ask(filled, question, bot).text

    assert kind in html and text in html
    assert "Kaynaklar" not in html


def test_clarifying_question_is_answered_in_the_same_turn(filled: psycopg.Connection) -> None:
    asked = _ask(filled, NEEDLE).text
    assert "is-clarify" in asked and f'name="earlier_question" value="{NEEDLE}"' in asked

    earlier = {"earlier_question": NEEDLE, "earlier_reply": "Hangi belge?", "clarifying": "true"}
    assert "24 saatte" in _ask(filled, "el kitabı", earlier=earlier).text
    assert "8 saatte" in _ask(filled, "kalite talimatı", earlier=earlier).text
    assert "Şunu anladım: " in _ask(filled, "bilmiyorum", earlier=earlier).text


def test_the_page_carries_the_question_for_the_next_one(filled: psycopg.Connection) -> None:
    first = _ask(filled, METAL).text
    carried = dict(re.findall(r'data-(question|reply)="([^"]*)"', first))
    assert carried["question"] == METAL and carried["reply"] in first

    earlier = {f"earlier_{name}": unescape(value) for name, value in carried.items()}
    follow_up = _ask(filled, "peki neydi?", earlier=earlier).text
    assert "is-answer" in follow_up and f'data-question="{METAL} peki neydi?"' in follow_up


def _open_source(
    db: psycopg.Connection,
    asked: str,
    user: str = "Deneme 1",
    bot: str = "Dikim botu",
    **changes: str,
) -> Reply:
    """Cevaptaki kaynağa basılınca giden formu gönderir."""
    fields = dict(re.findall(r'name="(chunk|quote)" value="([^"]+)"', asked)) | changes
    ids = {"user": str(_id(db, "users", user)), "bot": str(_id(db, "bots", bot))}
    response = _client(db).post("/source", data=ids | fields)
    return Reply(response.status_code, response.text)


def test_source_opens_its_page_with_the_sentence_marked(filled: psycopg.Connection) -> None:
    asked = _ask(filled, "Metal dedektörünün hassasiyeti kaç mm?").text

    html = _open_source(filled, asked).text

    marked = re.findall("<mark>(.*?)</mark>", html)
    assert marked == ["Metal dedektörünün hassasiyeti 1,0 mm olarak ayarlanır."]
    assert "Dedektör her vardiya başında" in html and "Dikiş payı" not in html

    following = re.findall(r'name="chunk" value="(\d+)"', html)[-1]
    assert "Dikiş payı" in _open_source(filled, "", chunk=following).text


def test_excel_source_opens_as_a_table_with_the_row_marked(filled: psycopg.Connection) -> None:
    html = _open_source(filled, _ask(filled, "M beden bel ölçüsü kaç cm?").text).text

    assert "<th>Bel (cm)</th>" in html and html.count("<tr") == 5
    assert re.search(r'class="marked"><td>3</td><td>M</td><td>78</td>', html)


def test_source_of_a_document_closed_to_the_user_is_refused(filled: psycopg.Connection) -> None:
    asked = _ask(filled, "Metal dedektörünün hassasiyeti kaç mm?").text
    filled.execute(
        "UPDATE documents SET visibility = 'private', owner_id = (SELECT min(id) FROM users)"
    )

    refused = _open_source(filled, asked, "Deneme 2")

    assert refused.status_code == 403 and "1,0 mm" not in refused.text


def _page_image(
    db: psycopg.Connection, address: str, user: str = "Deneme 1", **headers: str
) -> Any:
    """Paneldeki resim adresini, kişiyi değiştirerek ister."""
    fields = dict(re.findall(r"(\w+)=(\d+)", unescape(address)))
    fields["user"] = str(_id(db, "users", user))
    return _client(db).get("/page-image", params=fields, headers=headers)


def _drawn(number: int) -> bytes:
    with open_page((EXAMPLES / "Dikim el kitabı.pdf").read_bytes(), number) as page:
        return page.image()


def _image_address(html: str) -> str:
    found = re.search(r'<img src="(/page-image\?[^"]+)"', html)
    assert found is not None
    return found.group(1)


def test_pdf_source_shows_its_page_image_first_and_keeps_the_text(
    filled: psycopg.Connection,
) -> None:
    asked = _ask(filled, "Metal dedektörünün hassasiyeti kaç mm?").text
    html = _open_source(filled, asked).text

    address = _image_address(html)
    assert re.fullmatch(r"/page-image\?user=\d+&amp;bot=\d+&amp;chunk=\d+", address)
    assert re.search(r'<div class="reading" hidden>.*<mark>', html, re.DOTALL)
    image = _page_image(filled, address)
    assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    assert image.headers["cache-control"] == "no-store"
    assert image.content == _drawn(2) != _drawn(3)

    following = re.findall(r'name="chunk" value="(\d+)"', html)[-1]
    next_html = _open_source(filled, "", chunk=following).text
    assert _page_image(filled, _image_address(next_html)).content == _drawn(3)


def test_mark_on_the_page_image_returns_with_the_cited_page(filled: psycopg.Connection) -> None:
    html = _open_source(filled, _ask(filled, METAL).text).text
    assert "<rect" in html

    hidden = dict(re.findall(r'type="hidden" name="(cited|quote)" value="([^"]+)"', html))
    following = re.findall(r'name="chunk" value="(\d+)"', html)[-1]
    beside = _open_source(filled, "", chunk=following, **hidden).text
    back = re.findall(r'name="chunk" value="(\d+)"', beside)[0]

    assert "<rect" not in beside and "<mark>" not in beside
    assert _open_source(filled, "", chunk=back, **hidden).text.count("<rect") == html.count("<rect")


def test_page_image_of_a_document_closed_to_the_user_is_refused(
    filled: psycopg.Connection,
) -> None:
    address = _image_address(_open_source(filled, _ask(filled, METAL).text).text)
    filled.execute(
        "UPDATE documents SET visibility = 'private', owner_id = (SELECT min(id) FROM users)"
    )

    refused = _page_image(filled, address, "Deneme 2")

    assert refused.status_code == 403 and refused.headers["content-type"].startswith("text/html")


def test_page_image_is_not_given_to_other_sites(filled: psycopg.Connection) -> None:
    address = _image_address(_open_source(filled, _ask(filled, METAL).text).text)

    assert _page_image(filled, address, **{"sec-fetch-site": "cross-site"}).status_code == 403


@pytest.mark.parametrize("title", ["Ölçü tablosu", "Kalite talimatı"])
def test_excel_and_word_sources_have_no_page_image(filled: psycopg.Connection, title: str) -> None:
    row = filled.execute(
        "SELECT c.id FROM chunks c JOIN documents d ON d.id = document_id "
        "WHERE d.title = %s ORDER BY c.id DESC LIMIT 1",
        (title,),
    ).fetchone()
    assert row is not None
    html = _open_source(filled, "", chunk=str(row[0])).text

    assert "<img" not in html and 'class="view"' not in html and '<div class="reading" >' in html
    asked = f"/page-image?bot={_id(filled, 'bots', 'Dikim botu')}&chunk={row[0]}"
    assert _page_image(filled, asked).status_code == 403


class FakeVoice:
    def __init__(self) -> None:
        self.heard: list[tuple[bytes, str]] = []

    def transcribe(self, audio: bytes, audio_format: str) -> str:
        self.heard.append((audio, audio_format))
        return "Metal dedektörünün hassasiyeti kaç mm?"

    def speak(self, text: str) -> bytes:
        return text.encode()


class BrokenVoice(FakeVoice):
    def speak(self, text: str) -> bytes:
        raise ModelUnavailable("gizli ayrıntı")


def test_answer_carries_the_sentences_to_read_aloud(filled: psycopg.Connection) -> None:
    html = _ask(filled, "Metal dedektörünün hassasiyeti kaç mm?").text

    assert "Doğrulanamadı" not in html
    found = re.search(r'data-speech="([^"]*)"', html)
    assert found is not None
    assert json.loads(unescape(found[1])) == [
        "Metal dedektörünün hassasiyeti bir virgül sıfır milimetre olarak ayarlanır."
    ]


def test_value_read_from_a_scan_is_shown_but_not_read_aloud(filled: psycopg.Connection) -> None:
    table = {"kind": "table", "text": "", "header": ["Olcu", "M"], "rows": [["Bel (cm)", "42"]]}
    eyes = ScriptedEyes(json.dumps({"blocks": [table], "fully_read": True}))
    row = filled.execute("SELECT id FROM documents WHERE title = 'Taranmış föy'").fetchone()
    assert row is not None
    read_again(filled, row[0], VisionReader(eyes), fake_embed)

    html = _ask(filled, "M beden bel kaç cm?", "Taranmış föy botu").text

    assert "is-answer" in html and "42" in html
    assert "Doğrulanamadı, kaynaktan kontrol et" in html
    assert json.loads(unescape(html.split('data-speech="')[1].split('"')[0])) == [
        "Değer ekranda gösteriliyor."
    ]


def test_row_of_a_scan_is_marked_on_its_page_image(filled: psycopg.Connection) -> None:
    rows = [["Gramaj", "180 g/m²"], ["Paça ağzı", "18 cm"]]
    table = {"kind": "table", "text": "", "header": ["Özellik", "Değer"], "rows": rows}
    eyes = ScriptedEyes(json.dumps({"blocks": [table], "fully_read": True}))
    row = filled.execute("SELECT id FROM documents WHERE title = 'Taranmış föy'").fetchone()
    assert row is not None
    read_again(filled, row[0], VisionReader(eyes), fake_embed)

    asked = _ask(filled, "Paça ağzı kaç cm?", "Taranmış föy botu").text
    html = _open_source(filled, asked, bot="Taranmış föy botu").text

    top, height = (
        float(value) for value in re.findall(r'<rect [^>]*y="(.*?)".*height="(.*?)"', html)[0]
    )
    assert html.count("<rect") == 1
    assert 0.22 < top < top + height < 0.27  # sayfada "Paça ağzı: 18 cm" satırı


def test_recording_becomes_text_without_touching_the_disk(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("ses diske yazıldı")

    monkeypatch.setattr("tempfile.SpooledTemporaryFile", refuse)
    voice = FakeVoice()
    recording = b"x" * 2_000_000

    reply = _client(db, voice=voice).post(
        "/transcribe", content=recording, headers={"content-type": "audio/webm;codecs=opus"}
    )

    assert reply.json() == {"text": "Metal dedektörünün hassasiyeti kaç mm?"}
    assert voice.heard == [(recording, "webm")]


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


def test_voice_buttons_are_off_without_a_service(filled: psycopg.Connection) -> None:
    assert "Ses için model anahtarı gerekiyor" in _client(filled).get("/").text
    assert "Ses için model anahtarı" not in _client(filled, voice=FakeVoice()).get("/").text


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

    assert "Fotoğraf için model anahtarı gerekiyor" in _client(filled).get("/").text
    assert "Fotoğraf için model anahtarı" not in broken.get("/").text
    assert _client(filled).post("/read-photo", content=JPEG).status_code == 404


def test_page_lists_only_what_the_chosen_user_can_use(filled: psycopg.Connection) -> None:
    client = _client(filled)

    first = client.get("/", params={"user": _id(filled, "users", "Deneme 1")}).text
    second = client.get("/", params={"user": _id(filled, "users", "Deneme 2")}).text

    assert "Taranmış föy botu" in first and "Taranmış föy botu" not in second
    refused = _ask(filled, "Paça ağzı?", "Taranmış föy botu", "Deneme 2")
    assert refused.status_code == 403 and "sana açık değil" in refused.text


def test_documents_closed_to_the_user_are_not_named(filled: psycopg.Connection) -> None:
    filled.execute(
        "UPDATE documents SET visibility = 'private', "
        "owner_id = (SELECT min(id) FROM users) WHERE title = 'Ölçü tablosu'"
    )
    ids = {"user": _id(filled, "users", "Deneme 2"), "bot": _id(filled, "bots", "Dikim botu")}

    html = _client(filled).get("/", params=ids).text

    assert "Kalite talimatı" in html and "Ölçü tablosu" not in html


def test_test_model_is_announced_only_when_it_is_used(filled: psycopg.Connection) -> None:
    assert "Model anahtarı yok." in _client(filled).get("/").text
    assert "Model anahtarı yok." not in _client(filled, test_model=False).get("/").text


def test_model_failure_is_told_without_its_detail(filled: psycopg.Connection) -> None:
    reply = _ask(filled, NEEDLE, model=BrokenModel())

    assert reply.status_code == 503
    assert "Model servisi cevap vermiyor" in reply.text and "gizli ayrıntı" not in reply.text


def test_found_places_are_shown_when_the_model_cannot_answer(filled: psycopg.Connection) -> None:
    html = _ask(filled, NEEDLE, model=BrokenModel()).text

    chunks = re.findall(r'name="chunk" value="(\d+)"', html)
    assert 1 <= len(chunks) <= 3 and "Soruna en yakın yerler" in html
    ids = {"user": _id(filled, "users", "Deneme 1"), "bot": _id(filled, "bots", "Dikim botu")}
    opened = _client(filled).post("/source", data=ids | {"chunk": chunks[0]})
    assert opened.status_code == 200

    general = _ask(filled, NEEDLE, "Yazım yardımcısı", model=BrokenModel())
    assert general.status_code == 503 and "en yakın yerler" not in general.text


def test_a_code_missing_from_the_source_is_told_on_screen(filled: psycopg.Connection) -> None:
    html = _ask(filled, f"KX-450 {METAL}", model=Says(METAL_SENTENCE)).text

    assert "Sorduğun KX-450 bu kaynakta yazmıyor" in html
    assert "ekrandan kontrol et" in html  # sesli okunan cümleler arasında


def test_an_unconfirmed_answer_shows_its_source_not_its_text(filled: psycopg.Connection) -> None:
    wrong = {"quote": "uydurma", "text": "İğne 99 saatte değişir."}

    alone = _ask(filled, NEEDLE, model=Says(wrong)).text
    second = _ask(filled, NEEDLE, model=Says(METAL_SENTENCE, wrong)).text

    assert "is-unconfirmed" in alone and "doğrulayamadım" in alone and "99" not in alone
    assert 'name="chunk"' in alone and "uydurma" not in alone
    assert "is-answer" in second and "1 cümle doğrulanamadığı için gösterilmedi" in second


def test_missing_internet_is_told_apart_from_a_failing_service(
    filled: psycopg.Connection,
) -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("adres bulunamadı")

    http = httpx.Client(transport=httpx.MockTransport(unreachable))
    reply = _ask(filled, NEEDLE, model=OpenRouter(OpenRouterClient(http, "anahtar"), "m"))

    assert (reply.status_code, "İnternet bağlantısı yok" in reply.text) == (503, True)


def test_question_is_not_run_as_html(filled: psycopg.Connection) -> None:
    html = _ask(filled, f'"><script>x</script> {NEEDLE}').text

    assert "is-clarify" in html and "<script>" not in html


def test_empty_database_opens_and_other_hosts_are_refused(db: psycopg.Connection) -> None:
    client = _client(db)

    assert "python -m bot.demo" in client.get("/").text
    assert client.get("/", headers={"host": "baska-site.example"}).status_code == 400


def test_another_bot_is_offered_only_to_a_person_who_has_one(filled: psycopg.Connection) -> None:
    ids = {"user": _id(filled, "users", "Deneme 1"), "bot": _id(filled, "bots", "Dikim botu")}
    client = _client(filled)
    assert "Başka bota sor" in client.get("/", params=ids).text

    filled.execute("DELETE FROM bots WHERE id <> %s", (ids["bot"],))
    assert "Başka bota sor" not in client.get("/", params=ids).text
