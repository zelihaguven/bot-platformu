"""Satır eşleştirme, elde yazılmış yazı yerleriyle denenir."""

from pathlib import Path

import pytest
from test_ingest import make_pdf

from bot.document import Chunk, ChunkKind, SourceLocation
from bot.locating import Written, locate, place_chunks

HEADER = ("Kod", "Olcu", "Tol", "S", "M")


def _chunk(text: str, kind: ChunkKind = ChunkKind.TABLE_ROW, page: int = 1) -> Chunk:
    return Chunk(
        chunk_id="1", doc_id="d", kind=kind, text=text, title="", location=SourceLocation(page=page)
    )


def _row(*cells: str) -> Chunk:
    return _chunk(" | ".join(f"{name}: {cell}" for name, cell in zip(HEADER, cells, strict=True)))


def _line(top: float, *cells: str, left: float = 0.1) -> list[Written]:
    return [
        Written(cell, left + index * 0.1, top, left + index * 0.1 + 0.08, top + 0.02)
        for index, cell in enumerate(cells)
    ]


TABLE = [
    *_line(0.10, *HEADER),
    *_line(0.14, "XK010", "Across Front from HPS", "0", "614", "612"),
    *_line(0.18, "XK020", "Across Back from HPS", "0", "614", "612"),
    *_line(0.22, "XK030", "Waistband Height", "18", "2", "2"),
]


def test_similar_rows_are_told_apart_even_when_fractions_are_misread() -> None:
    front, back = locate(
        [
            _row("XK010", "Across Front from HPS", "0", "6 1/4", "6 1/2"),
            _row("XK020", "Across Back from HPS", "0", "6 1/4", "6 1/2"),
        ],
        TABLE,
    )

    assert front is not None and back is not None
    assert (front.top, front.top + front.height) == pytest.approx((0.14, 0.16))
    assert (back.top, back.top + back.height) == pytest.approx((0.18, 0.20))
    assert (back.left, back.left + back.width) == pytest.approx((0.1, 0.58))


@pytest.mark.parametrize(
    "absent",
    [
        _row("XK090", "Sleeve Length", "0", "2", "2"),
        _chunk("S: 2 | M: 2"),
        _chunk("Across HPS"),
        _chunk(""),
    ],
)
def test_unsure_row_gets_no_place(absent: Chunk) -> None:
    assert locate([absent], TABLE) == [None]
    assert locate([absent], []) == [None]


def test_row_written_on_several_lines_is_covered_whole() -> None:
    page = [
        *_line(0.30, "IP-1 recycled", "70", "NEEDLE AND"),
        *_line(0.33, "polyester thread", left=0.1),
        *_line(0.33, "BOTTOM", left=0.3),
        *_line(0.40, "IP-2 textured", "140", "LOOPER"),
        *_line(0.43, "filament yarn"),
    ]
    row = _chunk("Malzeme: IP-1 recycled polyester thread | Adet: 70 | Yer: NEEDLE AND BOTTOM")

    (place,) = locate([row], page)

    assert place is not None
    assert (place.top, place.top + place.height) == pytest.approx((0.30, 0.35))


def test_field_beside_another_field_is_marked_alone() -> None:
    page = [*_line(0.1, "Regional Fit", "US"), *_line(0.1, "Fit Type", "Loose", left=0.6)]

    (place,) = locate([_chunk("Regional Fit | US")], page)

    assert place is not None and place.left + place.width < 0.6


def test_only_pages_whose_text_is_in_the_picture_are_recognized(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "a.pdf", [["Needle size is 90"], []])
    chunks = [
        _chunk("Needle size is 90", ChunkKind.TEXT),
        _chunk("Kod: XK030 | Olcu: Waistband Height", page=2),
    ]
    seen: list[bytes] = []

    def writing_in(image: bytes) -> list[Written]:
        seen.append(image)
        return TABLE

    first, second = place_chunks(pdf, chunks, writing_in)

    assert len(seen) == 1
    assert first is None and second is not None
