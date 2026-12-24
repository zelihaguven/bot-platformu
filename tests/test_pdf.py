"""PDF'in yazısı ve etiketleri."""

from pathlib import Path

from shared_tika import MODEL, TIKA
from test_ingest import LONG, make_pdf

from bot.document import ElementKind
from bot.reading import read_file
from bot.xhtml import parse_xhtml

PAGE = '<html xmlns="http://www.w3.org/1999/xhtml"><head/><body>{}</body></html>'


def test_headings_are_found_by_their_numbers_and_steps_are_not(tmp_path: Path) -> None:
    lines = ["5.4.2 Needle Change Policy", "1. Stop the machine", "7. METAL DETECTION"]

    elements, _ = read_file(make_pdf(tmp_path / "a.pdf", [[*lines, *[LONG] * 4], []]), TIKA)

    headings = [element.text for element in elements if element.kind is ElementKind.HEADING]
    assert headings == [lines[0], lines[2]]
    assert {element.location.page for element in elements} == {1}


def test_word_split_at_the_line_end_is_whole_but_a_code_keeps_its_hyphen() -> None:
    body = '<div class="page"><p>Bant kesi-\nlince durun, iplik KN-\n4417</p></div>'

    parsed = parse_xhtml(PAGE.format(body).encode(), ".pdf")

    assert parsed.pages[0].text == "Bant kesilince durun, iplik KN- 4417"


def test_pages_come_in_order_and_links_are_left_out() -> None:
    body = (
        '<div class="page"><h2>Bakım</h2><table><tr><th>Ad</th><th colspan="2">Süre</th></tr>'
        '<tr><td>İğne</td><td>8</td><td>9</td></tr></table></div><div class="page" />'
        '<div class="page"><p>Son</p><div class="annotation">https://x</div></div>'
    )

    pages = parse_xhtml(PAGE.format(body).encode(), ".pdf").pages

    assert [[element.text for element in page.elements] for page in pages] == [
        ["Bakım", "Ad: İğne | Süre: 8 | Süre: 9"],
        [],
        ["Son"],
    ]
    assert pages[2].elements[0].location.page == 3


class Reordered:
    """Word'den çıkan PDF'te listenin maddeleri başlıklarından önce gelebiliyor."""

    keeps_blank_rows = True

    def read(self, content: bytes) -> bytes:
        filler = f"<p>{LONG}</p>" * 3
        items = "<ul><li>Clean the needle</li><li>Clean the bobbin</li></ul>"
        heads = "<h3>7.1 Needle</h3><h3>7.2 Bobbin</h3>"
        return PAGE.format(f'<div class="page">{items}{heads}{filler}</div>').encode()

    def look(self, png: bytes) -> bytes:
        raise AssertionError("sayfanın yazısı yetiyor")


def test_text_goes_back_under_its_heading(tmp_path: Path) -> None:
    lines = ["7.1 Needle", "Clean the needle", "7.2 Bobbin", "Clean the bobbin", *[LONG] * 3]

    elements, _ = read_file(make_pdf(tmp_path / "a.pdf", [lines]), Reordered())

    texts = dict.fromkeys(element.text for element in elements)
    assert list(texts)[:4] == lines[:4]


def test_a_failed_page_stops_the_waiting_ones(tmp_path: Path) -> None:
    class Failing:
        asked = 0
        keeps_blank_rows = True

        def read(self, content: bytes) -> bytes:
            return PAGE.format("").encode()

        def look(self, png: bytes) -> bytes:
            self.asked += 1
            raise RuntimeError("servis yok")

    tika = Failing()
    try:
        read_file(make_pdf(tmp_path / "a.pdf", [[]] * 60), tika)
    except RuntimeError as error:
        assert "servis yok" in str(error)
    assert 0 < tika.asked < 60
    assert MODEL.asked == 0
