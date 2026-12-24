"""Resim sayfaları: Tika gerçek, modelin cevabı hazır."""

import base64
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from shared_tika import MODEL, TIKA, ScriptedModel
from test_ingest import LONG, make_pdf

from bot.model import ModelUnavailable, ReplyIncomplete
from bot.reading import read_file
from bot.tika import TikaFailed, TikaServer
from bot.vision import Eyes, tidy

UNREAD = ["Resim ya da tablo var, tam okunamadı: sayfa 1"]


def _read(tmp_path: Path, reply: str | ModelUnavailable) -> tuple[list[tuple[str, str]], list[str]]:
    MODEL.reply = reply
    elements, warnings = read_file(make_pdf(tmp_path / "a.pdf", [[]]), TIKA)
    assert {element.location.page for element in elements} <= {1}
    return [(element.kind.value, element.text) for element in elements], warnings


def test_table_values_keep_their_column_names(tmp_path: Path) -> None:
    reply = """# Ölçüler
| Ölçü | S | M |
|---|---|---|
| Göğüs | 48 | |
| Boy \\| en | 1 1/8 | -1/4 |

| Ad | Değer |
|---|---|
| Pay | 1 cm |
Dikiş payı 1 cm"""

    assert _read(tmp_path, reply) == (
        [
            ("heading", "Ölçüler"),
            ("table_row", "Ölçü: Göğüs | S: 48"),
            ("table_row", "Ölçü: Boy | en | S: 1 1/8 | M: -1/4"),
            ("table_row", "Ad: Pay | Değer: 1 cm"),
            ("text", "Dikiş payı 1 cm"),
        ],
        [],
    )


def test_a_row_that_does_not_fit_the_header_loses_no_value(tmp_path: Path) -> None:
    reply = "| Ölçü | S |\n|---|---|\n| Bel | 40 | 42 |\n| Boy |"

    assert _read(tmp_path, reply)[0] == [
        ("table_row", "Ölçü | S"),
        ("table_row", "Bel | 40 | 42"),
        ("table_row", "Boy"),
    ]


def test_row_edges_are_kept_apart_from_the_values(tmp_path: Path) -> None:
    MODEL.reply = """| @üst | @alt | Ölçü | S | M |
|---|---|---|---|---|
| 50 | 100 | Ölçü | S | M |
| 100 | 150 | Bel | 38 | 40 |
| | | Kalça | 48 | 50 |
| 200 | 180 | Boy | 60 | 62 |
"""
    elements, _ = read_file(make_pdf(tmp_path / "a.pdf", [[]]), TIKA)

    assert [(element.text, element.location.band) for element in elements] == [
        ("Ölçü: Bel | S: 38 | M: 40", (0.1, 0.15)),
        ("Ölçü: Kalça | S: 48 | M: 50", None),
        ("Ölçü: Boy | S: 60 | M: 62", None),
    ]


def test_a_row_without_edges_loses_no_value(tmp_path: Path) -> None:
    reply = """| @üst | @alt | Ölçü | S | M |
|---|---|---|---|---|
| 100 | 150 | Bel | 38 | 40 |
| Kalça | 48 | 50 |
"""
    texts = [text for _, text in _read(tmp_path, reply)[0]]

    assert "Bel | 38 | 40" in texts
    assert "Kalça | 48 | 50" in texts
    assert not any("@" in text or "100" in text for text in texts)


def test_every_line_stays_as_the_model_wrote_it(tmp_path: Path) -> None:
    lines = ["12. dikiş", "- 3 mm", "2*3*4 a_b_c", "<5 & >3", "+1/4", "1) ~~x~~ `y`", "===", "En 5"]

    assert [text for _, text in _read(tmp_path, "\n".join(lines))[0]] == lines


def test_a_mark_already_escaped_is_not_escaped_again() -> None:
    assert tidy("2\\*3 *4") == "2\\*3 \\*4"


def test_an_unreadable_value_marks_the_page(tmp_path: Path) -> None:
    assert _read(tmp_path, "Bel (okunamadı)") == ([("text", "Bel (okunamadı)")], UNREAD)


def test_an_empty_page_is_not_an_unread_page(tmp_path: Path) -> None:
    with pytest.raises(ModelUnavailable):
        _read(tmp_path, ModelUnavailable("yok"))
    assert _read(tmp_path, "(boş sayfa)") == ([], [])


@pytest.mark.parametrize("reply", ["(okunamadı)", ReplyIncomplete("yarım")])
def test_a_page_the_model_cannot_read_keeps_its_own_text(
    tmp_path: Path, reply: str | ModelUnavailable
) -> None:
    MODEL.reply = reply
    elements, warnings = read_file(make_pdf(tmp_path / "a.pdf", [["Bel 42 cm"]]), TIKA)

    assert [element.text for element in elements] == ["Bel 42 cm"]
    assert warnings == UNREAD


def test_only_a_number_missing_from_the_text_of_the_page_is_marked(tmp_path: Path) -> None:
    MODEL.reply = "Bel 42,5 cm\nBel 43 cm\nLastikli"

    elements, _ = read_file(make_pdf(tmp_path / "a.pdf", [["Bel 42.5 cm"]]), TIKA)

    assert [element.numbers_unconfirmed for element in elements] == [False, True, False]


def test_an_unreachable_service_stops_the_upload(tmp_path: Path) -> None:
    with pytest.raises(ModelUnavailable, match="anahtar geçersiz"):
        _read(tmp_path, ModelUnavailable("anahtar geçersiz"))


def test_a_picture_nobody_asked_about_never_reaches_the_model() -> None:
    """Tika, Word ya da sunum içindeki resimleri de sorabilir; para harcanmaz."""
    model = ScriptedModel()
    url = "data:image/png;base64," + base64.b64encode(b"\x89PNG x").decode()
    content = [{"type": "text", "text": "oku"}, {"type": "image_url", "image_url": {"url": url}}]
    asked = {"messages": [{"role": "user", "content": content}]}

    reply = httpx.post(f"{Eyes(model).url}/v1/chat/completions", content=json.dumps(asked))

    assert reply.json()["choices"][0]["message"]["content"].strip() == ""
    assert model.asked == 0


def test_a_picture_tika_did_not_show_to_the_model_is_not_taken_as_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tika = TikaServer(Eyes(ScriptedModel()))
    monkeypatch.setattr(tika, "_sent", lambda content: b"<html/>")
    with pytest.raises(ValueError, match="modele sormadı"):
        tika.look(b"\x89PNG")


def test_a_broken_file_does_not_stop_tika(tmp_path: Path) -> None:
    with pytest.raises(TikaFailed):
        TIKA.read(bytes.fromhex("d0cf11e0a1b11ae1") + b"bozuk" * 200)
    assert _read(tmp_path, "Bel")[0] == [("text", "Bel")]


def test_a_reader_that_died_is_opened_again() -> None:
    tika = TikaServer(Eyes(ScriptedModel()))
    tika._url = "http://127.0.0.1:9"
    with pytest.raises(ValueError, match="cevap vermiyor"):
        tika.read(b"Bel 42 cm")
    assert b"Bel 42 cm" in tika.read(b"Bel 42 cm")


def test_tika_closes_even_when_the_program_is_killed() -> None:
    program = (
        "from bot.tika import TikaServer; from bot.vision import Eyes; import time;"
        "tika = TikaServer(Eyes(None)); tika.read(b'Bel');"
        "print(tika._url, flush=True); time.sleep(60)"
    )
    with subprocess.Popen([sys.executable, "-c", program], stdout=subprocess.PIPE) as running:
        assert running.stdout
        url = running.stdout.readline().decode().strip()
        httpx.get(f"{url}/version").raise_for_status()
        running.kill()
    deadline = time.monotonic() + 15
    with pytest.raises(ConnectionRefusedError):
        while time.monotonic() < deadline:
            socket.create_connection(("127.0.0.1", int(url.rpartition(":")[2]))).close()
            time.sleep(0.2)


def test_two_programs_cannot_share_the_bridge() -> None:
    first = Eyes(None)
    with pytest.raises(OSError):
        Eyes(None, port=int(first.url.rpartition(":")[2]))


def test_a_tika_running_elsewhere_reads_text_but_never_guesses_a_picture(tmp_path: Path) -> None:
    TIKA.read(b"x")  # Açılsın; adresi başka yerde çalışan Tika'nın yerine geçer.
    model = ScriptedModel()
    elsewhere = TikaServer(Eyes(model), TIKA._url)

    elements, warnings = read_file(
        make_pdf(tmp_path / "a.pdf", [[LONG] * 4, ["Bel 42 cm"]]), elsewhere
    )

    assert elements[-1].text == "Bel 42 cm"
    assert warnings == ["Resim ya da tablo var, tam okunamadı: sayfa 2"]
    assert model.asked == MODEL.asked == 0


_COLUMNS = "0 G " + " ".join(f"{x} 300 m {x} 500 l S" for x in (60, 200, 340))
_HEADER_BOX = "0 G " + " ".join(f"{x} 760 m {x} 830 l S" for x in (60, 200, 340))
_NOTE_BOX = "0 G 60 300 400 60 re S"


def _picture(width: int, height: int, bottom: int) -> str:
    return f"q {width} 0 0 {height} 40 {bottom} cm BI /W 1 /H 1 /BPC 8 /CS /G ID x EI Q"


@pytest.mark.parametrize(
    ("drawing", "lines", "seen_by_model"),
    [
        ("", 4, False),
        (_NOTE_BOX, 4, False),
        (_HEADER_BOX, 4, False),
        (_picture(90, 60, 770), 4, False),  # antetteki logo
        ("", 0, True),
        (_COLUMNS, 4, True),
        (_picture(500, 700, 60), 4, True),  # üstünde dijital yazı da olan tarama
    ],
)
def test_only_pages_the_text_layer_cannot_carry_go_to_the_model(
    tmp_path: Path, drawing: str, lines: int, seen_by_model: bool
) -> None:
    MODEL.reply = "Modelin okuduğu"
    elements, warnings = read_file(make_pdf(tmp_path / "a.pdf", [[LONG] * lines], drawing), TIKA)

    assert (elements[0].text == "Modelin okuduğu") is seen_by_model
    assert (MODEL.asked == 1) is seen_by_model and not warnings
