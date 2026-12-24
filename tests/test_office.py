"""Excel ve Word okuma; dosyalar testte üretilir."""

from pathlib import Path
from typing import Any

import openpyxl
import PIL.Image
import psycopg
import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from openpyxl.drawing.image import Image

from bot.answering import Source
from bot.document import Element, ElementKind
from bot.embedding import without_vectors
from bot.excel import display_number, parse_workbook
from bot.ingest import add_document
from bot.reading import TextLayerReader
from bot.word import parse_word


def _workbook(path: Path, rows: list[list[Any]], title: str = "Tork") -> Path:
    workbook = openpyxl.Workbook()
    sheet = workbook.worksheets[0]
    sheet.title = title
    for row in rows:
        sheet.append(row)
    workbook.save(path)
    return path


def _rows(elements: list[Element]) -> list[str]:
    return [element.text for element in elements if element.kind is ElementKind.TABLE_ROW]


@pytest.mark.parametrize(
    ("value", "number_format", "shown"),
    [
        (12.5, "General", "12,5"),
        (1250, "#,##0", "1.250"),
        (0.125, "0.0%", "12,5%"),
        (-3.2, '0.00" mm"', "-3,20 mm"),
        (7, "000", "007"),
        (1250.5, "#,##0.00 [$₺-41F]", "1.250,50 ₺"),
    ],
)
def test_excel_numbers_are_written_as_shown(value: float, number_format: str, shown: str) -> None:
    assert display_number(value, number_format) == shown


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([["Kod", "Tork"], ["A-1", 12], ["A-2", None]], ["Kod: A-1 | Tork: 12", "Kod: A-2"]),
        ([["Not: tork 12 Nm"], ["Not: sıkma 8 Nm"]], ["Not: tork 12 Nm", "Not: sıkma 8 Nm"]),
        ([["Kod", None, "Tork"]], ["Kod | (boş) | Tork"]),
    ],
)
def test_excel_rows_carry_their_headers(
    tmp_path: Path, rows: list[list[Any]], expected: list[str]
) -> None:
    elements, warnings = parse_workbook(_workbook(tmp_path / "a.xlsx", rows))

    assert (_rows(elements), warnings) == (expected, [])


def test_excel_title_goes_to_the_section_and_group_names_to_the_labels(tmp_path: Path) -> None:
    rows: list[list[Any]] = [
        ["Örnek mont ölçüleri", None, None],
        [None, "Beden", "Beden"],
        ["Ölçü", "S", "M"],
        ["Boy", 60, 62],
    ]

    titled, _ = parse_workbook(_workbook(tmp_path / "a.xlsx", rows[:1] + rows[2:]))
    grouped, _ = parse_workbook(_workbook(tmp_path / "b.xlsx", rows))

    assert titled[0].text == grouped[0].text == "Tork · Örnek mont ölçüleri"
    assert _rows(titled) == ["Ölçü: Boy | S: 60 | M: 62"]
    assert _rows(grouped) == ["Ölçü: Boy | Beden S: 60 | Beden M: 62"]


def test_excel_formula_without_a_saved_value_is_reported(tmp_path: Path) -> None:
    path = _workbook(tmp_path / "a.xlsx", [["Kod", "Toplam"], ["A-1", "=1+2"]])

    _, warnings = parse_workbook(path)

    assert warnings == ["Tork sayfası B2: formülün kayıtlı değeri yok, okunamadı."]


def test_excel_pictures_are_reported(tmp_path: Path) -> None:
    PIL.Image.new("RGB", (8, 8)).save(tmp_path / "a.png")
    workbook = openpyxl.load_workbook(_workbook(tmp_path / "a.xlsx", [["Kod"]]))
    workbook["Tork"].add_image(Image(tmp_path / "a.png"), "B2")
    workbook.save(tmp_path / "a.xlsx")

    _, warnings = parse_workbook(tmp_path / "a.xlsx")

    assert warnings == ["Tork sayfası: 1 resim okunamadı."]


def test_word_headings_tables_and_header_text(tmp_path: Path) -> None:
    document = Document()
    document.sections[0].header.paragraphs[0].text = "Ürün: Örnek mont"
    document.add_heading("Dikim", 1)
    document.add_heading("İplik gerginliği 120 g", 2)
    document.add_paragraph("Her vardiyada ölçülür.")
    table = document.add_table(rows=3, cols=3)
    for row, texts in zip(
        table.rows, [("Dikiş", "Adım", "İğne"), ("Yan", "4", "90"), ("Kol", "", "80")], strict=True
    ):
        for cell, text in zip(row.cells, texts, strict=True):
            cell.text = text
    document.save(str(tmp_path / "a.docx"))

    elements, warnings = parse_word(tmp_path / "a.docx")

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


def test_word_two_column_form_keeps_its_first_row_and_merged_cells(tmp_path: Path) -> None:
    document = Document()
    table = document.add_table(rows=3, cols=2)
    for row, texts in zip(
        table.rows, [("Kumaş", "Pamuk"), ("En", "150"), ("", "160")], strict=True
    ):
        for cell, text in zip(row.cells, texts, strict=True):
            cell.text = text
    table.cell(1, 0).merge(table.cell(2, 0))
    document.save(str(tmp_path / "a.docx"))

    elements, _ = parse_word(tmp_path / "a.docx")

    assert _rows(elements) == ["Kumaş | Pamuk", "En | 150", "En | 160"]


def test_word_inserted_text_is_read_and_deleted_text_is_not(tmp_path: Path) -> None:
    document = Document()
    paragraph = document.add_paragraph("Sıcaklık ")
    for tag, text in (("del", "<w:delText>150</w:delText>"), ("ins", "<w:t>160</w:t>")):
        paragraph._p.append(
            parse_xml(f'<w:{tag} {nsdecls("w")} w:id="1" w:author="x"><w:r>{text}</w:r></w:{tag}>')
        )
    document.save(str(tmp_path / "a.docx"))

    elements, _ = parse_word(tmp_path / "a.docx")

    assert [element.text for element in elements] == ["Sıcaklık 160"]


def test_uploaded_excel_row_and_word_section_are_shown_as_the_place(
    db: psycopg.Connection, tmp_path: Path
) -> None:
    row = db.execute("INSERT INTO users (name) VALUES ('A') RETURNING id").fetchone()
    assert row is not None
    excel = _workbook(tmp_path / "tork.xlsx", [["Kod", "Tork"], ["A-1", 12]], "Değerler")
    document = Document()
    document.add_heading("Dikim", 1)
    document.add_paragraph("Her vardiyada ölçülür.")
    document.save(str(tmp_path / "dikim.docx"))

    for path in (excel, tmp_path / "dikim.docx"):
        add_document(db, path, row[0], TextLayerReader(), without_vectors)

    chunks = db.execute(
        "SELECT d.title, c.page, c.section, c.sheet_row, c.content, d.id, c.id, "
        "c.numbers_unconfirmed FROM chunks c JOIN documents d ON d.id = c.document_id ORDER BY c.id"
    )
    assert [(source.title, source.place) for source in (Source(*chunk) for chunk in chunks)] == [
        ("tork", "Değerler sayfası, satır 2"),
        ("dikim", "Dikim"),
    ]


@pytest.mark.parametrize("name", ["a.xlsx", "a.docx", "a.zip"])
def test_unreadable_file_is_refused(db: psycopg.Connection, tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_text("bozuk")

    with pytest.raises(ValueError, match=name):
        add_document(db, tmp_path / name, 1, TextLayerReader(), without_vectors)
