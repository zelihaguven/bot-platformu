"""Görsel okuyucu, modelin yerine hazır cevaplarla denenir."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from test_ingest import LONG, make_pdf

from bot.model import ModelUnavailable, ReplyIncomplete
from bot.reading import ReadPage, read_pdf
from bot.vision import SparingReader, VisionReader


class ScriptedEyes:
    def __init__(self, reply: str | ModelUnavailable) -> None:
        self.reply = reply

    def read_image(self, system: str, png: bytes, schema: Mapping[str, Any]) -> str:
        assert png.startswith(b"\x89PNG")
        if isinstance(self.reply, ModelUnavailable):
            raise self.reply
        return self.reply


def _block(kind: str, text: str = "", header: Any = (), rows: Any = ()) -> dict[str, Any]:
    return {"kind": kind, "text": text, "header": list(header), "rows": list(rows)}


def _read(tmp_path: Path, reply: str | ModelUnavailable) -> ReadPage:
    (page,) = read_pdf(make_pdf(tmp_path / "a.pdf", [[]]), VisionReader(ScriptedEyes(reply)))
    return page


def test_table_values_keep_their_column_names(tmp_path: Path) -> None:
    table = _block(
        "table", "", ["Ölçü", "S", "M"], [["Göğüs", "48", ""], ["Boy", "60"], ["", "", ""]]
    )
    blocks = [
        _block("heading", "Ölçüler"),
        table,
        _block("text", "Dikiş payı 1 cm"),
        _block("text"),
    ]

    page = _read(tmp_path, json.dumps({"blocks": blocks, "fully_read": True}))

    assert [(element.kind.value, element.text) for element in page.elements] == [
        ("heading", "Ölçüler"),
        ("table_row", "Ölçü: Göğüs | S: 48"),
        ("table_row", "Boy | 60"),
        ("text", "Dikiş payı 1 cm"),
    ]
    assert page.complete
    assert {element.location.page for element in page.elements} == {1}


def test_an_unreadable_value_marks_the_page(tmp_path: Path) -> None:
    blocks = [_block("text", "Bel (okunamadı)")]

    page = _read(tmp_path, json.dumps({"blocks": blocks, "fully_read": True}))

    assert (len(page.elements), page.complete) == (1, False)


def test_every_number_on_a_page_without_text_is_marked(tmp_path: Path) -> None:
    blocks = [
        _block("table", "", ["Ölçü", "M"], [["Bel", "42"], ["Kol", ""]]),
        _block("text", "Pay 1 cm"),
    ]

    page = _read(tmp_path, json.dumps({"blocks": blocks, "fully_read": True}))

    assert [element.numbers_unconfirmed for element in page.elements] == [True, False, True]


def test_only_a_number_missing_from_the_text_of_the_page_is_marked(tmp_path: Path) -> None:
    lines = ["Bel 42,5 cm", "Bel 43 cm", "Lastikli"]
    reply = json.dumps({"blocks": [_block("text", line) for line in lines], "fully_read": True})
    pdf = make_pdf(tmp_path / "a.pdf", [["Bel 42.5 cm"]])

    (page,) = read_pdf(pdf, VisionReader(ScriptedEyes(reply)))

    assert [element.numbers_unconfirmed for element in page.elements] == [False, True, False]


@pytest.mark.parametrize("reply", ["{}", ReplyIncomplete("yarım")])
def test_a_broken_reply_leaves_the_page_unread(
    tmp_path: Path, reply: str | ModelUnavailable
) -> None:
    page = _read(tmp_path, reply)

    assert (page.elements, page.complete) == ([], False)


def test_an_unreachable_service_stops_the_upload(tmp_path: Path) -> None:
    with pytest.raises(ModelUnavailable):
        _read(tmp_path, ModelUnavailable("anahtar geçersiz"))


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
    reply = json.dumps({"blocks": [_block("text", "Modelin okuduğu")], "fully_read": True})
    pdf = make_pdf(tmp_path / "a.pdf", [[LONG] * lines], drawing)

    (page,) = read_pdf(pdf, SparingReader(VisionReader(ScriptedEyes(reply))))

    assert (page.elements[0].text == "Modelin okuduğu") is seen_by_model
    assert page.complete
