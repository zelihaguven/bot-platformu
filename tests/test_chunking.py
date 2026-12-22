import pytest

from bot.chunking import CHUNK_MAX_CHARS, build_chunks, numbered_depth
from bot.document import Box, ChunkKind, DocumentMeta, Element, ElementKind, SourceLocation

META = DocumentMeta(doc_id="d1", title="Ölçü föyü")


def element(kind: ElementKind, text: str, page: int = 1) -> Element:
    return Element(kind=kind, text=text, location=SourceLocation(page=page))


def test_heading_sets_section_of_following_chunks() -> None:
    chunks = build_chunks(
        [element(ElementKind.HEADING, "Kurulum"), element(ElementKind.TEXT, "Fişi takın.")], META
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
        META,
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
        META,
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
        META,
    )

    assert chunks[-1].section == "PNT-4417 ölçü föyü · Ölçü tablosu"


def test_paragraphs_merge_up_to_the_limit_on_the_same_page() -> None:
    long_text = "kelime " * 60
    chunks = build_chunks(
        [element(ElementKind.TEXT, text) for text in (long_text, long_text, long_text)], META
    )

    assert len(chunks) == 2
    assert all(len(chunk.text) <= CHUNK_MAX_CHARS for chunk in chunks)


def test_table_row_and_code_are_never_merged_or_split() -> None:
    code = "SELECT " + "A, " * 500 + "B FROM T;"
    chunks = build_chunks(
        [
            element(ElementKind.TEXT, "Önce"),
            element(ElementKind.TABLE_ROW, "A: 1"),
            element(ElementKind.TABLE_ROW, "A: 2"),
            element(ElementKind.CODE, code),
        ],
        META,
    )

    assert [chunk.kind for chunk in chunks] == [
        ChunkKind.TEXT,
        ChunkKind.TABLE_ROW,
        ChunkKind.TABLE_ROW,
        ChunkKind.CODE,
    ]
    assert chunks[-1].text == code


def test_overlong_paragraph_is_split_at_sentence_boundaries() -> None:
    text = " ".join(f"Bu {index}. cümle biraz uzunca yazılmış bir cümledir." for index in range(60))

    chunks = build_chunks([element(ElementKind.TEXT, text)], META)

    assert len(chunks) > 1
    assert all(len(chunk.text) <= CHUNK_MAX_CHARS for chunk in chunks)
    assert all(chunk.text.endswith(".") for chunk in chunks)


def test_chunk_ids_are_stable_and_unique() -> None:
    elements = [element(ElementKind.TABLE_ROW, "A: 1"), element(ElementKind.TABLE_ROW, "A: 1")]

    first, second = build_chunks(elements, META), build_chunks(elements, META)

    assert [chunk.chunk_id for chunk in first] == [chunk.chunk_id for chunk in second]
    assert len({chunk.chunk_id for chunk in first}) == 2


def test_merging_paragraphs_keeps_ocr_uncertain_tokens() -> None:
    uncertain = Element(
        kind=ElementKind.TEXT,
        text="Değer 12,5.",
        location=SourceLocation(page=1),
        numbers_unconfirmed=True,
        ocr_uncertain=("12,5",),
    )

    chunks = build_chunks([element(ElementKind.TEXT, "Önce."), uncertain], META)

    assert chunks[0].ocr_uncertain == ("12,5",)
    assert chunks[0].numbers_unconfirmed


def _ocr(kind: ElementKind, text: str, uncertain: tuple[str, ...] = ()) -> Element:
    return Element(
        kind, text, SourceLocation(page=1), numbers_unconfirmed=True, ocr_uncertain=uncertain
    )


def test_an_uncertain_word_does_not_spread_to_its_neighbours_or_the_section() -> None:
    # bir blokta belirsiz okunan sözcük birleşen komşu öğede ve bölümün parçalarında
    # doğru okunmuş olabilir; işaret yalnız kendi öğesinde kalır.
    elements = [
        _ocr(ElementKind.HEADING, "KIDS SIZES", ("KIDS",)),
        _ocr(ElementKind.TEXT, "KIDS stripe 12 mm", ("12",)),
        _ocr(ElementKind.TEXT, "Shoulder kids 48mm", ("KIDS",)),
        _ocr(ElementKind.TEXT, "Collar 7 mm"),
    ]

    chunks = build_chunks(elements, META)

    by_text = {chunk.text: chunk.ocr_uncertain for chunk in chunks}
    assert by_text["KIDS stripe 12 mm"] == ("12",)
    assert "KIDS" in by_text["Shoulder kids 48mm Collar 7 mm"]


def test_an_uncertain_number_in_the_heading_still_reaches_the_chunk() -> None:
    # başlıkta belirsiz "12", metindeki başka bir "12" yüzünden açılmamalı.
    elements = [
        _ocr(ElementKind.HEADING, "Tork 12 Nm", ("12",)),
        _ocr(ElementKind.TEXT, "Paket 12 pcs"),
    ]

    [chunk] = build_chunks(elements, META)

    assert "12" in chunk.ocr_uncertain


def _band_page(page: int, band: str, value: str) -> list[Element]:
    return [
        element(ElementKind.TABLE_ROW, f"{band} | Sayfa {page}", page),
        element(ElementKind.TABLE_ROW, f"Ölçü {page} | {value}", page),
    ]


def test_cell_repeated_from_the_first_page_becomes_the_documents_search_identity() -> None:
    pages = [_band_page(page, "Örnek Antrenman Pantolonu", f"{page}0") for page in (1, 2, 3)]
    chunks = build_chunks([item for page in pages for item in page], META)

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
        assert {chunk.document_identity for chunk in build_chunks(elements, META)} == {""}
    for elements in ([i for p in empty for i in p], text_only):
        assert {chunk.document_identity for chunk in build_chunks(elements, META)} == {""}


def test_table_row_context_is_added_to_its_chunk_section() -> None:
    meta = DocumentMeta(doc_id="d", title="Föy", language="en")
    elements = [
        Element(ElementKind.HEADING, "POMs", SourceLocation(page=1)),
        Element(
            ElementKind.TABLE_ROW, "Dim: SL095 | MD: 10 3/4", SourceLocation(page=1), context="Tall"
        ),
        Element(ElementKind.TABLE_ROW, "Dim: SL100 | MD: 7 1/4", SourceLocation(page=1)),
    ]

    chunks = build_chunks(elements, meta)

    assert [chunk.section for chunk in chunks] == ["POMs · Tall", "POMs"]
    # Tablo notu ayrıca saklanır: başlık (POMs) not değildir.
    assert [chunk.table_note for chunk in chunks] == ["Tall", ""]


def _uncertain_heading_page() -> list[Element]:
    page = SourceLocation(page=1)
    return [
        Element(
            ElementKind.HEADING,
            "iABC-1234 ölçü föyü",
            page,
            numbers_unconfirmed=True,
            ocr_uncertain=("iABC-1234",),
        ),
        Element(
            ElementKind.TABLE_ROW,
            "Beden: M | Etiket kodu: ETK-3392",
            page,
            numbers_unconfirmed=True,
        ),
    ]


def test_uncertain_heading_value_reaches_the_chunks_of_its_section() -> None:
    """başlık parça değil, bölüm adı olur; belirsiz işareti de parçaya geçmeli."""
    meta = DocumentMeta(doc_id="d", title="föy", language="tr")
    [row] = build_chunks(_uncertain_heading_page(), meta)

    assert row.section == "iABC-1234 ölçü föyü"
    assert row.ocr_uncertain == ("iABC-1234",)


def _placed(kind: ElementKind, text: str, left: float, top: float, right: float) -> Element:
    box = Box(
        page=1, left=left, top=top, right=right, bottom=top + 9, page_width=612, page_height=792
    )
    return Element(kind, text, SourceLocation(page=1, boxes=(box,)))


_RIGHT_TABLE = [
    _placed(ElementKind.TABLE_ROW, "%: 0-0.99 | Score: 5", 133, 533, 184),
    _placed(ElementKind.TABLE_ROW, "%: 1-1.99 | Score: 4", 133, 546, 184),
]
_LEFT_TABLE = [
    _placed(ElementKind.TABLE_ROW, "%: 95-100 | Score: 5", 42, 533, 98),
    _placed(ElementKind.TABLE_ROW, "%: 90-94.99 | Score: 4", 42, 546, 98),
]


def _sections(elements: list[Element]) -> dict[str, str]:
    meta = DocumentMeta(doc_id="d", title="Belge", language="en")
    return {chunk.text: chunk.section for chunk in build_chunks(elements, meta)}


def test_side_by_side_tables_take_the_heading_above_them() -> None:
    """Yan yana iki tablo: okuma sırası başlıkları önce, sonra sağ tabloyu, sonra sol tabloyu
    verir. Her satır kendi üstündeki başlığın bölümünde olmalı;
    sağdaki başlık soldaki tablonun satırlarına geçmemeli."""
    elements = [
        _placed(ElementKind.HEADING, "PTH", 45, 487, 70),
        _placed(ElementKind.HEADING, "OQL/SQL", 145, 487, 179),
        *_RIGHT_TABLE,
        *_LEFT_TABLE,
    ]

    sections = _sections(elements)

    assert sections["%: 95-100 | Score: 5"].endswith("PTH")
    assert sections["%: 90-94.99 | Score: 4"].endswith("PTH")
    assert sections["%: 0-0.99 | Score: 5"].endswith("OQL/SQL")


def test_table_without_a_heading_above_it_does_not_take_the_neighbours_heading() -> None:
    """Okuyucu sol tablonun başlığını düşürdü ("PTH"): sol tablo sağdakinin başlığını
    ("OQL/SQL") almaz; sayfadaki genel başlıkta ya da önceki bölümde kalır."""
    general = _placed(ElementKind.HEADING, "Supplier Scorecard", 40, 100, 570)
    right = _placed(ElementKind.HEADING, "OQL/SQL", 145, 487, 179)

    alone = _sections([right, *_RIGHT_TABLE, *_LEFT_TABLE])
    under = _sections([general, right, *_RIGHT_TABLE, *_LEFT_TABLE])

    assert alone["%: 0-0.99 | Score: 5"].endswith("OQL/SQL")
    assert "OQL/SQL" not in alone["%: 95-100 | Score: 5"]
    assert under["%: 90-94.99 | Score: 4"] == "Supplier Scorecard"
    assert under["%: 1-1.99 | Score: 4"].endswith("OQL/SQL")


def test_rows_without_boxes_keep_the_last_heading() -> None:
    """Konum kutusu olmayan öğelerde (Markdown, Excel) bölüm okuma sırasındaki son başlıktır."""
    heading = Element(ElementKind.HEADING, "Ölçüler", SourceLocation(), level=1)
    row = Element(ElementKind.TABLE_ROW, "Bel: 38", SourceLocation())

    assert _sections([heading, row])["Bel: 38"] == "Ölçüler"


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


def _on_page(kind: ElementKind, text: str, page: int, top: float) -> Element:
    box = Box(
        page=page, left=40, top=top, right=500, bottom=top + 9, page_width=612, page_height=792
    )
    return Element(kind, text, SourceLocation(page=page, boxes=(box,)))


def test_headerless_rows_at_the_top_of_a_page_do_not_take_the_previous_pages_section() -> None:
    elements = [
        _on_page(ElementKind.HEADING, "SS28-1000003-HOODIE", 1, 10),
        _on_page(ElementKind.HEADING, "BOM", 1, 30),
        _on_page(ElementKind.TABLE_ROW, "Item: BG-1 | Color: Clear", 1, 60),
        _on_page(ElementKind.TABLE_ROW, "Base Size | LG | Tolerance | KNIT 1", 2, 20),
        _on_page(ElementKind.TABLE_ROW, "Item: BG-2 | Color: White", 2, 40),
        _on_page(ElementKind.HEADING, "POMs", 2, 80),
    ]

    sections = _sections(elements)

    assert sections["Base Size | LG | Tolerance | KNIT 1"] == "SS28-1000003-HOODIE"
    assert sections["Item: BG-2 | Color: White"].endswith("BOM")  # tablonun devamı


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
        _on_page(ElementKind.HEADING, "1.6 Vendor Program", 1, 10),
        _on_page(ElementKind.HEADING, "Tier 1: Starting", 1, 20),
        _on_page(ElementKind.HEADING, "Key expectations:", 1, 30),
        _on_page(ElementKind.TABLE_ROW, "Score: 70%", 1, 40),
        _on_page(ElementKind.HEADING, "Tier 2: Growing", 1, 50),
        _on_page(ElementKind.HEADING, "Key expectations:", 1, 60),
        _on_page(ElementKind.TABLE_ROW, "Score: 80%", 1, 70),
        _on_page(ElementKind.HEADING, "1.7 Audits", 1, 80),
        _on_page(ElementKind.TABLE_ROW, "Audit: Yearly", 1, 90),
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
        _on_page(ElementKind.HEADING, "4.3 Vendor Management", 1, 10),
        _on_page(ElementKind.HEADING, "4.3.2 QA Scorecard", 1, 30),
        _on_page(ElementKind.TABLE_ROW, "%: 95-100 | Score: 5", 1, 50),
        _on_page(ElementKind.HEADING, "PTH", 1, 70),
        _on_page(ElementKind.TABLE_ROW, "%: 90-94 | Score: 4", 1, 90),
        _on_page(ElementKind.HEADING, "4.4 Audits", 1, 110),
        _on_page(ElementKind.TABLE_ROW, "Audit: Yearly", 1, 130),
    ]

    sections = _sections(elements)

    assert sections["%: 95-100 | Score: 5"] == "4.3 Vendor Management · 4.3.2 QA Scorecard"
    assert sections["%: 90-94 | Score: 4"] == "4.3 Vendor Management · 4.3.2 QA Scorecard · PTH"
    assert sections["Audit: Yearly"] == "4.4 Audits"
