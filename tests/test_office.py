"""Word, Excel, metin ve sunum okuma. Dosyalar testte üretilir, eskileri Tika'nın kısaltılmış
çıktısıyla denenir."""

from pathlib import Path
from typing import Any

import openpyxl
import psycopg
import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from shared_tika import TIKA

from bot.answering import Source
from bot.document import Element, ElementKind
from bot.embedding import without_vectors
from bot.ingest import add_document
from bot.reading import read_file
from bot.web.document import read_part
from bot.xhtml import parse_xhtml

PAGE = '<html xmlns="http://www.w3.org/1999/xhtml"><head/><body>{}</body></html>'
OLD_SHEET = """<div class="page"><h1>Tolerans</h1>
<table><tbody><tr>\t<td>Kod</td>\t<td>Ölçü</td>\t<td>Tol</td></tr><tr />
<tr>\t<td>A1</td>\t<td />\t<td>1.234,50</td></tr>
<tr>\t<td>A2</td>\t<td>7,25</td></tr></tbody></table></div><div class="package-entry" />"""
SLIDES = """<div class="slide"><div class="slide-master-content"><p>Her slaytta</p></div>
<div class="slide-content"><p>İplik gerginliği 120 gram</p></div></div>
<div class="slide"><div class="slide-content"><table>
<tr><td>Kumaş</td><td>İğne</td><td>Not</td></tr>
<tr><td>Denim</td><td>100</td><td>Kalın</td></tr></table></div>
<div class="notes"><p>Not: yavaş dik</p></div></div>"""


def _workbook(path: Path, rows: list[list[Any]], title: str = "Tork", merged: str = "") -> Path:
    workbook = openpyxl.Workbook()
    sheet = workbook.worksheets[0]
    sheet.title = title
    for row in rows:
        sheet.append(row)
    if merged:
        sheet.merge_cells(merged)
    workbook.save(path)
    return path


def _rows(elements: list[Element]) -> list[str]:
    return [element.text for element in elements if element.kind is ElementKind.TABLE_ROW]


def test_excel_numbers_are_written_as_shown(tmp_path: Path) -> None:
    shown = {
        "12,5": (12.5, "General"),
        "1.250": (1250, "#,##0"),
        "12,5%": (0.125, "0.0%"),
        "-3,20 mm": (-3.2, '0.00" mm"'),
        "007": (7, "000"),
        "1.250,50 ₺": (1250.5, "#,##0.00 [$₺-41F]"),
    }
    workbook = openpyxl.Workbook()
    sheet = workbook.worksheets[0]
    sheet.append(["Ad", "Değer"])
    for value, number_format in shown.values():
        sheet.append(["x", value])
        sheet.cell(sheet.max_row, 2).number_format = number_format
    workbook.save(tmp_path / "a.xlsx")

    elements, _ = read_file(tmp_path / "a.xlsx", TIKA)

    assert _rows(elements) == [f"Ad: x | Değer: {text}" for text in shown]


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([["Kod", "Tork"], ["A-1", 12], ["A-2", None]], ["Kod: A-1 | Tork: 12", "Kod: A-2"]),
        ([["Not: tork 12 Nm"], ["Not: sıkma 8 Nm"]], ["Not: tork 12 Nm", "Not: sıkma 8 Nm"]),
        ([["Kod", None, "Tork"]], ["Kod | (boş) | Tork"]),
        ([["Kod", "A", "B"], [None, None, 5]], ["B: 5"]),
    ],
)
def test_excel_rows_carry_their_headers(
    tmp_path: Path, rows: list[list[Any]], expected: list[str]
) -> None:
    elements, warnings = read_file(_workbook(tmp_path / "a.xlsx", rows), TIKA)

    assert (_rows(elements), warnings) == (expected, [])


def test_columns_with_the_same_name_carry_the_name_of_their_group(tmp_path: Path) -> None:
    rows: list[list[Any]] = [
        [None, "Ön", None, "Arka", None],
        ["Ölçü", "S", "M", "S", "M"],
        ["Boy", 60, 62, 70, 72],
    ]
    elements, _ = read_file(_workbook(tmp_path / "a.xlsx", rows, merged="B1:C1"), TIKA)

    assert _rows(elements) == ["Ölçü: Boy | Ön S: 60 | Ön M: 62 | Arka S: 70 | Arka M: 72"]


def test_excel_title_goes_to_the_section(tmp_path: Path) -> None:
    rows: list[list[Any]] = [["Örnek mont ölçüleri", None], ["Ölçü", "S"], ["Boy", 60]]

    elements, _ = read_file(_workbook(tmp_path / "a.xlsx", rows), TIKA)

    assert elements[0].text == "Tork · Örnek mont ölçüleri"
    assert _rows(elements) == ["Ölçü: Boy | S: 60"]


def test_old_excel_keeps_its_columns_and_row_numbers() -> None:
    parsed = parse_xhtml(PAGE.format(OLD_SHEET).encode(), ".xls", keeps_blank_rows=True)
    elements = parsed.pages[0].elements

    assert [(e.text, e.location.row) for e in elements] == [
        ("Tolerans", None),
        ("Kod: A1 | Tol: 1.234,50", 3),
        ("Kod: A2 | Ölçü: 7,25", 4),
    ]
    assert parsed.pictures == 1


def test_slides_are_numbered_and_their_template_is_left_out() -> None:
    parsed = parse_xhtml(PAGE.format(SLIDES).encode(), ".pptx")

    assert [(e.text, e.location.page) for page in parsed.pages for e in page.elements] == [
        ("İplik gerginliği 120 gram", 1),
        ("Kumaş: Denim | İğne: 100 | Not: Kalın", 2),
        ("Not: yavaş dik", 2),
    ]


def _table(document: Any, rows: list[tuple[str, ...]]) -> Any:
    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    for row, texts in zip(table.rows, rows, strict=True):
        for cell, text in zip(row.cells, texts, strict=True):
            cell.text = text
    return table


def test_word_headings_tables_and_header_text(tmp_path: Path) -> None:
    document = Document()
    document.sections[0].header.paragraphs[0].text = "Ürün: Örnek mont"
    document.add_heading("Dikim", 1)
    document.add_heading("İplik gerginliği 120 g", 2)
    document.add_paragraph("Her vardiyada ölçülür.")
    _table(document, [("Dikiş", "Adım", "İğne"), ("Yan", "4", "90"), ("Kol", "", "80")])
    document.save(str(tmp_path / "a.docx"))

    elements, warnings = read_file(tmp_path / "a.docx", TIKA)

    assert [(element.kind.value, element.text) for element in elements] == [
        ("text", "Ürün: Örnek mont"),
        ("heading", "Dikim"),
        ("heading", "İplik gerginliği 120 g"),
        ("text", "İplik gerginliği 120 g"),
        ("text", "Her vardiyada ölçülür."),
        ("table_row", "Dikiş: Yan | Adım: 4 | İğne: 90"),
        ("table_row", "Dikiş: Kol | İğne: 80"),
    ]
    assert warnings == []


def test_word_two_column_form_keeps_its_first_row(tmp_path: Path) -> None:
    document = Document()
    _table(document, [("Kumaş", "Pamuk"), ("En", "150")])
    document.save(str(tmp_path / "a.docx"))

    elements, _ = read_file(tmp_path / "a.docx", TIKA)

    assert _rows(elements) == ["Kumaş | Pamuk", "En | 150"]


def test_word_value_is_not_put_under_a_wrong_column_after_a_merged_cell(tmp_path: Path) -> None:
    document = Document()
    table = _table(document, [("Ölçü", "S", "M"), ("Boy", "", "62"), ("Kol", "20", "21")])
    table.cell(1, 0).merge(table.cell(1, 1))
    document.save(str(tmp_path / "a.docx"))

    elements, _ = read_file(tmp_path / "a.docx", TIKA)

    assert _rows(elements) == ["Ölçü | S | M", "Boy | 62", "Kol | 20 | 21"]


def test_word_inserted_text_is_read_and_deleted_text_is_not(tmp_path: Path) -> None:
    document = Document()
    paragraph = document.add_paragraph("Sıcaklık ")
    for tag, text in (("del", "<w:delText>150</w:delText>"), ("ins", "<w:t>160</w:t>")):
        paragraph._p.append(
            parse_xml(f'<w:{tag} {nsdecls("w")} w:id="1" w:author="x"><w:r>{text}</w:r></w:{tag}>')
        )
    document.save(str(tmp_path / "a.docx"))

    elements, _ = read_file(tmp_path / "a.docx", TIKA)

    assert [element.text for element in elements] == ["Sıcaklık 160"]


def test_excel_sheet_and_word_section_are_shown_as_the_place(
    db: psycopg.Connection, tmp_path: Path
) -> None:
    row = db.execute("INSERT INTO users (name) VALUES ('A') RETURNING id").fetchone()
    bot = db.execute(
        "INSERT INTO bots (owner_id, name, instructions) VALUES (%s, 'B', '') RETURNING id", row
    ).fetchone()
    assert row is not None and bot is not None
    excel = _workbook(tmp_path / "tork.xlsx", [["Kod", "Tork"], ["A-1", 12]], "Değerler")
    document = Document()
    document.add_heading("Dikim", 1)
    document.add_paragraph("Her vardiyada ölçülür.")
    document.save(str(tmp_path / "dikim.docx"))

    for path in (excel, tmp_path / "dikim.docx"):
        add_document(db, path, row[0], TIKA, without_vectors, bot_id=bot[0])

    chunks = db.execute(
        "SELECT d.title, c.page, c.section, c.sheet_row, c.content, d.id, c.id, "
        "c.numbers_unconfirmed FROM chunks c JOIN documents d ON d.id = c.document_id ORDER BY c.id"
    )
    in_excel, in_word = (Source(*chunk) for chunk in chunks)
    assert (in_excel.place, in_word.place) == ("Değerler", "Dikim")
    shown = read_part(db, row[0], bot[0], in_excel.chunk_id, ["Tork: 12"])
    assert [(line.names, line.values, line.number, line.marked) for line in shown.rows] == [
        (("Kod", "Tork"), ("A-1", "12"), None, True)
    ]


@pytest.mark.parametrize("name", ["a.xlsx", "a.docx", "a.pdf", "a.zip"])
def test_unreadable_file_is_refused(db: psycopg.Connection, tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_bytes(b"PK\x03\x04bozuk")

    with pytest.raises(ValueError, match=name):
        add_document(db, tmp_path / name, 1, TIKA, without_vectors)


def test_half_of_a_file_is_not_taken_as_the_whole(tmp_path: Path) -> None:
    whole = _workbook(tmp_path / "a.xlsx", [["Kod", "Tork"], ["A-1", 12]]).read_bytes()
    (tmp_path / "a.xlsx").write_bytes(whole[: len(whole) * 9 // 10])

    with pytest.raises(ValueError, match="bozuk"):
        read_file(tmp_path / "a.xlsx", TIKA)
