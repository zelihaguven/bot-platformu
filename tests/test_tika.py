"""Tika'nın gerçek çıktısından kısaltılmış örnekler; servis testte çalışmaz."""

from pathlib import Path

import httpx
import psycopg
import pytest

from bot.document import ElementKind
from bot.embedding import without_vectors
from bot.ingest import add_document, readable_kinds
from bot.reading import TextLayerReader
from bot.tika import parse_xhtml, read_with_tika

PAGE = '<html xmlns="http://www.w3.org/1999/xhtml"><head/><body>{}</body></html>'
SHEET = """<div class="page"><h1>Tolerans</h1>
<table><tbody><tr>\t<td>Kod</td>\t<td>Ölçü</td>\t<td>Tol</td></tr>
<tr>\t<td>A1</td>\t<td />\t<td>1.234,50</td></tr>
<tr>\t<td>A2</td>\t<td>7,25</td></tr></tbody></table></div><div class="package-entry" />"""
SLIDES = """<div class="slide"><div class="slide-master-content"><p>Her slaytta</p></div>
<div class="slide-content"><p>İplik gerginliği 120 gram</p></div></div>
<div class="slide"><div class="slide-content"><table>
<tr><td>Kumaş</td><td>İğne</td><td>Not</td></tr>
<tr><td>Denim</td><td>100</td><td>Kalın</td></tr></table></div>
<div class="notes"><p>Not: yavaş dik</p></div></div>"""
WORD = """<div class="header"><p class="header">KN-1</p><p class="header">KN-1</p></div>
<h1>İğne 90 kuralı</h1><p>Her gün\n bakılır.<img src="embedded:a.png"/></p>"""


def _texts(body: str, kind: str) -> list[tuple[str, int | str | None]]:
    elements, _ = parse_xhtml(PAGE.format(body).encode(), kind)
    return [(e.text, e.location.page or e.location.sheet) for e in elements]


def test_old_excel_values_keep_their_columns_and_get_no_row_number() -> None:
    elements, warnings = parse_xhtml(PAGE.format(SHEET).encode(), ".xls")
    assert [e.text for e in elements] == [
        "Tolerans",
        "Kod: A1 | Tol: 1.234,50",
        "Kod: A2 | Ölçü: 7,25",
    ]
    assert {(e.location.sheet, e.location.row) for e in elements} == {("Tolerans", None)}
    assert warnings == ["1 resim ya da gömülü dosya okunamadı."]


def test_slides_are_numbered_and_their_template_is_left_out() -> None:
    assert _texts(SLIDES, ".pptx") == [
        ("İplik gerginliği 120 gram", 1),
        ("Kumaş: Denim | İğne: 100 | Not: Kalın", 2),
        ("Not: yavaş dik", 2),
    ]


def test_old_word_keeps_headings_and_tells_about_pictures() -> None:
    elements, warnings = parse_xhtml(PAGE.format(WORD).encode(), ".doc")
    assert [(e.kind, e.text) for e in elements] == [
        (ElementKind.TEXT, "KN-1"),
        (ElementKind.HEADING, "İğne 90 kuralı"),
        (ElementKind.TEXT, "İğne 90 kuralı"),
        (ElementKind.TEXT, "Her gün bakılır."),
    ]
    assert warnings


def test_without_tika_the_reason_is_told(
    db: psycopg.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TIKA_URL", raising=False)
    path = tmp_path / "a.doc"
    path.write_bytes(b"x")
    assert ".doc" not in readable_kinds() and ".pdf" in readable_kinds()
    with pytest.raises(ValueError, match="Tika gerekiyor"):
        add_document(db, path, 1, TextLayerReader(), without_vectors)


@pytest.mark.parametrize(("status", "reason"), [(422, "bozuk"), (None, "cevap vermiyor")])
def test_failure_of_tika_is_told_in_a_sentence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int | None, reason: str
) -> None:
    def put(url: str, **kwargs: object) -> httpx.Response:
        if status is None:
            raise httpx.ConnectError("yok")
        return httpx.Response(status, request=httpx.Request("PUT", url))

    monkeypatch.setenv("TIKA_URL", "http://tika")
    monkeypatch.setattr("httpx.put", put)
    path = tmp_path / "a.doc"
    path.write_bytes(b"x")
    with pytest.raises(ValueError, match=reason):
        read_with_tika(path)
