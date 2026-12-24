from dataclasses import replace

import pytest

from bot.chunking import CHUNK_MAX_CHARS, build_chunks, numbered_depth
from bot.document import Element, ElementKind, SourceLocation

TITLE = "Ölçü föyü"


def element(kind: ElementKind, text: str, page: int = 1) -> Element:
    return Element(kind=kind, text=text, location=SourceLocation(page=page))


def test_heading_sets_section_of_following_chunks() -> None:
    chunks = build_chunks(
        [element(ElementKind.HEADING, "Kurulum"), element(ElementKind.TEXT, "Fişi takın.")], TITLE
    )

    assert len(chunks) == 1
    assert chunks[0].section == "Kurulum"
    assert chunks[0].embed_text == "Ölçü föyü | Kurulum\nFişi takın."


def test_section_keeps_the_document_heading_as_context() -> None:
    chunks = build_chunks(
        [
            element(ElementKind.HEADING, "PNT-4417 ölçü föyü"),
            element(ElementKind.HEADING, "Ölçü tablosu"),
            element(ElementKind.TABLE_ROW, "Bel: 38,0"),
        ],
        TITLE,
    )

    assert chunks[0].section == "PNT-4417 ölçü föyü · Ölçü tablosu"


def test_headings_after_content_are_siblings_not_children_of_the_first() -> None:
    """İçerikten sonra gelen ilk başlık belge başlığı değildir (taranmış föy: önce sayfa başı
    satırı, sonra "Cover Sheet Properties"); sonraki bölüm başlıkları onun altına girmez."""
    chunks = build_chunks(
        [
            element(ElementKind.TEXT, "SS27-1000001 föyü"),
            element(ElementKind.HEADING, "Cover Sheet Properties"),
            element(ElementKind.TABLE_ROW, "Sample Status | Fit Approved"),
            element(ElementKind.HEADING, "BOM"),
            element(ElementKind.TABLE_ROW, "Material: Shell"),
        ],
        TITLE,
    )

    assert [chunk.section for chunk in chunks] == ["", "Cover Sheet Properties", "BOM"]


def test_first_heading_with_a_code_stays_the_root_after_content() -> None:
    """Önce sayfa numarası, sonra kod taşıyan belge başlığı: kod bölüm yolunda kalır."""
    chunks = build_chunks(
        [
            element(ElementKind.TEXT, "Sayfa 1 / 12"),
            element(ElementKind.HEADING, "PNT-4417 ölçü föyü"),
            element(ElementKind.HEADING, "Ölçü tablosu"),
            element(ElementKind.TABLE_ROW, "Bel: 70"),
        ],
        TITLE,
    )

    assert chunks[-1].section == "PNT-4417 ölçü föyü · Ölçü tablosu"


def test_paragraphs_merge_up_to_the_limit_on_the_same_page() -> None:
    long_text = "kelime " * 60
    chunks = build_chunks(
        [element(ElementKind.TEXT, text) for text in (long_text, long_text, long_text)], TITLE
    )

    assert len(chunks) == 2
    assert all(len(chunk.text) <= CHUNK_MAX_CHARS for chunk in chunks)


def test_table_rows_are_never_merged_or_split() -> None:
    rows = ["A: 1", "A: " + "2, " * 500]
    chunks = build_chunks(
        [element(ElementKind.TEXT, "Önce"), *(element(ElementKind.TABLE_ROW, row) for row in rows)],
        TITLE,
    )

    assert [chunk.text for chunk in chunks] == ["Önce", *rows]


def test_a_paragraph_joined_to_one_read_from_a_picture_is_marked_too() -> None:
    seen = replace(element(ElementKind.TEXT, "Değer 12,5."), numbers_unconfirmed=True)

    [chunk] = build_chunks([element(ElementKind.TEXT, "Önce."), seen], TITLE)

    assert chunk.numbers_unconfirmed


def test_overlong_paragraph_is_split_at_sentence_boundaries() -> None:
    text = " ".join(f"Bu {index}. cümle biraz uzunca yazılmış bir cümledir." for index in range(60))

    chunks = build_chunks([element(ElementKind.TEXT, text)], TITLE)

    assert len(chunks) > 1
    assert all(len(chunk.text) <= CHUNK_MAX_CHARS for chunk in chunks)
    assert all(chunk.text.endswith(".") for chunk in chunks)


def _band_page(page: int, band: str, value: str) -> list[Element]:
    return [
        element(ElementKind.TABLE_ROW, f"{band} | Sayfa {page}", page),
        element(ElementKind.TABLE_ROW, f"Ölçü {page} | {value}", page),
    ]


def test_cell_repeated_from_the_first_page_becomes_the_documents_search_identity() -> None:
    pages = [_band_page(page, "Örnek Antrenman Pantolonu", f"{page}0") for page in (1, 2, 3)]
    chunks = build_chunks([item for page in pages for item in page], TITLE)

    assert {chunk.document_identity for chunk in chunks} == {"Örnek Antrenman Pantolonu"}
    assert "Antrenman" not in chunks[1].text
    assert chunks[1].embed_text == "Ölçü föyü\nÖrnek Antrenman Pantolonu\nÖlçü 1 | 10"


def test_identity_needs_the_first_page_most_pages_and_a_real_cell() -> None:
    later = [_band_page(page, "Ara başlık", "1") for page in (2, 3, 4, 5)]
    rare = [_band_page(1, "Kapak", "1"), _band_page(2, "Kapak", "2")]
    empty = [_band_page(page, "(boş)", "1") for page in (1, 2, 3)]
    name = "Örnek Antrenman Pantolonu"
    text_only = [element(ElementKind.TEXT, name, page) for page in (1, 2, 3)]
    first = [element(ElementKind.TEXT, "Kapak", 1)]

    for elements in ([*first, *(i for p in later for i in p)], [i for p in rare for i in p]):
        assert {chunk.document_identity for chunk in build_chunks(elements, TITLE)} == {""}
    for elements in ([i for p in empty for i in p], text_only):
        assert {chunk.document_identity for chunk in build_chunks(elements, TITLE)} == {""}


def _sections(elements: list[Element]) -> dict[str, str]:
    return {chunk.text: chunk.section for chunk in build_chunks(elements, TITLE)}


def _heading(text: str, level: int | None = None) -> Element:
    return Element(ElementKind.HEADING, text, SourceLocation(page=1), level=level)


def _row(text: str) -> Element:
    return Element(ElementKind.TABLE_ROW, text, SourceLocation(page=1))


def test_headings_without_level_are_siblings() -> None:
    """Düzeyi bilinmeyen başlık öncekinin altına girmez: kopuk parça ("FW") kök olmaz."""
    sections = _sections([_heading("FW"), _row("A: 1"), _heading("POMs"), _row("Bel: 38")])

    assert sections == {"A: 1": "FW", "Bel: 38": "POMs"}


def test_code_carrying_first_heading_stays_the_root() -> None:
    """kod taşıyan ilk başlık belge başlığıdır; sonraki başlıklar altına girer."""
    root = "SS28-1000002-TEE CHART"
    sections = _sections([_heading(root), _heading("BOM"), _row("Kod: BG-1"), _heading(root)])

    assert sections == {"Kod: BG-1": f"{root} · BOM"}


def test_levelled_headings_still_nest() -> None:
    """Düzey kanıtı olan başlıklar (Markdown, Excel) iç içe kalır."""
    elements = [_heading("Kılavuz", 1), _heading("Kurulum", 2), _row("Adım: 1")]

    assert _sections(elements) == {"Adım: 1": "Kılavuz · Kurulum"}


@pytest.mark.parametrize(
    ("text", "depth"),
    [
        ("4.3 Vendor Management", 2),
        ("4.3.2 QA Scorecard", 3),
        ("1.6 VENDOR QUALITY PROGRAM (VQP)", 2),
        ("1. Hood crossover should be 7/8", None),  # madde numarası
        ("3 Kurulum", None),
        ("12.5 mm stripe width", None),  # değer taşıyan başlık
    ],
)
def test_only_dotted_numbers_give_a_heading_level(text: str, depth: int | None) -> None:
    assert numbered_depth(text) == depth


def test_repeated_generic_heading_nests_under_the_previous_distinct_heading() -> None:
    # Her seviyenin altında aynı adlı "Key expectations:".
    elements = [
        element(ElementKind.HEADING, "1.6 Vendor Program"),
        element(ElementKind.HEADING, "Tier 1: Starting"),
        element(ElementKind.HEADING, "Key expectations:"),
        element(ElementKind.TABLE_ROW, "Score: 70%"),
        element(ElementKind.HEADING, "Tier 2: Growing"),
        element(ElementKind.HEADING, "Key expectations:"),
        element(ElementKind.TABLE_ROW, "Score: 80%"),
        element(ElementKind.HEADING, "1.7 Audits"),
        element(ElementKind.TABLE_ROW, "Audit: Yearly"),
    ]

    sections = _sections(elements)

    assert sections["Score: 70%"] == "1.6 Vendor Program · Tier 1: Starting · Key expectations:"
    assert sections["Score: 80%"] == "1.6 Vendor Program · Tier 2: Growing · Key expectations:"
    assert sections["Audit: Yearly"] == "1.7 Audits"


def test_generic_heading_in_an_unnumbered_document_is_replaced_by_the_next_distinct_one() -> None:
    elements = [
        _heading("Cutting"),
        _heading("Notes"),
        _row("Grain: straight"),
        _heading("Sewing"),
        _row("SPI: 12"),
        _heading("Notes"),
        _row("Thread: poly"),
    ]

    assert _sections(elements) == {
        "Grain: straight": "Cutting · Notes",
        "SPI: 12": "Sewing",
        "Thread: poly": "Sewing · Notes",
    }


def test_numbered_headings_nest_and_plain_ones_stay_under_them() -> None:
    # "4.3 …" > "4.3.2 …"; numarasız başlık numaralı yolun altında kardeş.
    elements = [
        element(ElementKind.HEADING, "4.3 Vendor Management"),
        element(ElementKind.HEADING, "4.3.2 QA Scorecard"),
        element(ElementKind.TABLE_ROW, "%: 95-100 | Score: 5"),
        element(ElementKind.HEADING, "PTH"),
        element(ElementKind.TABLE_ROW, "%: 90-94 | Score: 4"),
        element(ElementKind.HEADING, "4.4 Audits"),
        element(ElementKind.TABLE_ROW, "Audit: Yearly"),
    ]

    sections = _sections(elements)

    assert sections["%: 95-100 | Score: 5"] == "4.3 Vendor Management · 4.3.2 QA Scorecard"
    assert sections["%: 90-94 | Score: 4"] == "4.3 Vendor Management · 4.3.2 QA Scorecard · PTH"
    assert sections["Audit: Yearly"] == "4.4 Audits"
