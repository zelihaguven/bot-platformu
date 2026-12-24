"""Alıntının sayfa resmindeki yeri ve aynı anda gelen istekler."""

import io
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pypdfium2
import pytest
from PIL import Image, ImageOps
from test_ingest import make_pdf

from bot.reading import Page, ReadPage, open_page, read_pdf


@pytest.mark.parametrize("page_box", ["", "/Rotate 90", "/Rotate 180", "/CropBox [20 500 400 800]"])
def test_mark_covers_the_ink_of_the_quote(tmp_path: Path, page_box: str) -> None:
    pdf = make_pdf(tmp_path / "a.pdf", [["Bel 42 cm"]]).read_bytes()
    # Sayfa sözlüğüne eklenen alan dosyadaki yerleri kaydırır; PDFium tabloyu kendisi onarır.
    pdf = pdf.replace(b"/MediaBox", f"{page_box} /MediaBox".encode())

    with open_page(pdf, 1) as page:
        (mark,) = page.find("bel 42  cm")
        picture = Image.open(io.BytesIO(page.image())).convert("L")

    ink = ImageOps.invert(picture).point(lambda level: 255 if level > 100 else 0).getbbox()
    assert ink is not None
    width, height = picture.size
    corners = (mark.left, mark.top, mark.left + mark.width, mark.top + mark.height)
    drawn = (ink[0] / width, ink[1] / height, ink[2] / width, ink[3] / height)
    assert corners == pytest.approx(drawn, abs=0.01)


def test_quote_over_two_lines_gets_a_mark_on_each(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "a.pdf", [["Bel", "42 cm", "Kol 60 cm"]]).read_bytes()
    with open_page(pdf, 1) as page:
        first, second = page.find("Bel 42 cm")
    assert first.top < second.top


def test_word_split_at_the_line_end_is_whole_but_a_code_keeps_its_hyphen(tmp_path: Path) -> None:
    lines = ["Bant kesi-", "lince durun", "Iplik KN-", "4417"]
    pdf = make_pdf(tmp_path / "a.pdf", [lines]).read_bytes()
    with open_page(pdf, 1) as page:
        assert page.text().split() == ["Bant", "kesilince", "durun", "Iplik", "KN-4417"]
        assert len(page.find("kesilince")) == 2
        assert len(page.find("KN-4417")) == 2


@pytest.mark.parametrize("quote", ["5 mm", "Pay 3 mm", "Yok", ""])
def test_unsure_place_is_not_marked(tmp_path: Path, quote: str) -> None:
    """Başka sayının içinde, sayfada iki kez ya da hiç geçmeyen alıntı."""
    pdf = make_pdf(tmp_path / "a.pdf", [["Pay 15 mm", "Pay 3 mm", "Pay 3 mm"]]).read_bytes()
    with open_page(pdf, 1) as page:
        assert page.find(quote) == []


def test_pages_can_be_read_at_the_same_time(tmp_path: Path) -> None:
    lines = [f"satir {number}" for number in range(40)]
    pdf = make_pdf(tmp_path / "a.pdf", [lines, lines[::-1]]).read_bytes()

    def read(number: int) -> tuple[str, bytes, int]:
        with open_page(pdf, number % 2 + 1) as page:
            return page.text(), page.image(), len(page.find("satir 7"))

    expected = [read(0), read(1)]
    with ThreadPoolExecutor(8) as threads:
        for number, seen in enumerate(threads.map(read, range(60))):
            assert seen == expected[number % 2]


def test_pages_are_read_together_and_returned_in_order(tmp_path: Path) -> None:
    together = threading.Barrier(3)
    first_waits = threading.Event()

    class Reader:
        def read(self, page: Page) -> ReadPage:
            page.image()
            together.wait(timeout=10)
            if page.number == 1:
                assert first_waits.wait(timeout=10)
            elif page.number == 3:
                first_waits.set()
            return ReadPage(page.number, [], complete=True)

    pages = read_pdf(make_pdf(tmp_path / "a.pdf", [["Bel"]] * 3), Reader())

    assert [page.number for page in pages] == [1, 2, 3]


def test_a_failed_page_stops_the_waiting_ones(tmp_path: Path) -> None:
    seen: list[int] = []
    failed = threading.Event()

    class Reader:
        def read(self, page: Page) -> ReadPage:
            seen.append(page.number)
            if page.number == 1:
                failed.set()
                raise RuntimeError("servis yok")
            assert failed.wait(timeout=10)
            threading.Event().wait(0.05)
            return ReadPage(page.number, [], complete=True)

    with pytest.raises(RuntimeError, match="servis yok"):
        read_pdf(make_pdf(tmp_path / "a.pdf", [["Bel"]] * 60), Reader())

    assert len(seen) < 60


def test_photo_taken_sideways_is_opened_upright_as_one_page() -> None:
    photo = Image.new("RGB", (400, 200), "white")
    photo.paste("red", (0, 0, 200, 200))
    exif = Image.Exif()
    exif[0x0112] = 6  # Telefon dik tutulmuş: gösterirken saat yönünde çeyrek dönecek.
    file = io.BytesIO()
    photo.save(file, "JPEG", exif=exif)

    with open_page(file.getvalue(), 1) as page:
        assert page.size() == (200, 400) and page.needs_model()
        shown = Image.open(io.BytesIO(page.image())).convert("RGB")
    top, bottom = shown.resize((1, 2), Image.Resampling.BOX).tobytes()[2::3]
    assert top < 60 and bottom > 200  # Üst yarı kırmızı, alt yarı beyaz: mavisi böyle ayrılır.


def test_small_print_in_a_picture_does_not_change() -> None:
    noise = Image.effect_noise((2576, 1000), 80).convert("RGB")
    file = io.BytesIO()
    noise.save(file, "PNG")
    with open_page(file.getvalue(), 1) as page:
        assert Image.open(io.BytesIO(page.image())).convert("RGB").tobytes() == noise.tobytes()


def test_broken_picture_is_an_error() -> None:
    with pytest.raises(pypdfium2.PdfiumError), open_page(b"\x89PNG bozuk", 1):
        pass
