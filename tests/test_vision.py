"""Görsel okuyucu, modelin yerine hazır cevaplarla denenir."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from test_ingest import make_pdf

from bot.model import ModelUnavailable, ReplyIncomplete
from bot.reading import ReadPage, read_pdf
from bot.vision import VisionReader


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


@pytest.mark.parametrize("reply", ["{}", ReplyIncomplete("yarım")])
def test_a_broken_reply_leaves_the_page_unread(
    tmp_path: Path, reply: str | ModelUnavailable
) -> None:
    page = _read(tmp_path, reply)

    assert (page.elements, page.complete) == ([], False)


def test_an_unreachable_service_stops_the_upload(tmp_path: Path) -> None:
    with pytest.raises(ModelUnavailable):
        _read(tmp_path, ModelUnavailable("anahtar geçersiz"))
