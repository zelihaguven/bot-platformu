"""Dosyayı öğelere çevirir. Yazıyı hep Tika okur; resim ya da çizili tablo olan sayfanın resmini
Tika'nın görsel modülü okur."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from zipfile import is_zipfile

from pypdfium2 import PdfiumError

from bot.document import Element
from bot.drawing import PAGE_KINDS, open_pages
from bot.plain import parse_plain
from bot.text import numbers_in
from bot.tika import PAGES_AT_ONCE, Tika, TikaFailed
from bot.vision import UNREAD_MARK
from bot.xhtml import Read, parse_xhtml

_TEXT_KINDS = (".txt", ".md")
_ZIPPED_KINDS = (".docx", ".xlsx", ".xlsm", ".pptx", ".odt")
READABLE_KINDS = sorted([*PAGE_KINDS, *_TEXT_KINDS, *_ZIPPED_KINDS, ".doc", ".xls", ".ppt"])
"""RTF yok: Tika tablosunu satırlara ayırmıyor, değer hangi sütunun olduğu bilinmeden kalıyordu."""
_BLANK_PAGE = "(boş sayfa)"


def read_file(path: Path, tika: Tika) -> tuple[list[Element], list[str]]:
    """Öğeler ve uyarılar; uyarı okunamayan içeriği söyler."""
    kind = path.suffix.lower()
    if kind not in READABLE_KINDS:
        raise ValueError(f"Bu dosya türü yüklenemiyor: {path.name}")
    if kind in _TEXT_KINDS:
        return parse_plain(path)
    try:
        if kind in PAGE_KINDS:
            return _read_pages(path.read_bytes(), kind, tika)
        if kind in _ZIPPED_KINDS and not is_zipfile(path):
            raise TikaFailed("Yarım kalmış ya da şifreli")  # Tika bulabildiği kadarını verirdi.
        parsed = parse_xhtml(tika.read(path.read_bytes()), kind, tika.keeps_blank_rows)
    except (TikaFailed, PdfiumError) as error:
        raise ValueError(f"Dosya bozuk ya da şifreli, açılamadı: {path.name}") from error
    unread = f"{parsed.pictures} resim ya da gömülü dosya okunamadı."
    elements = [element for page in parsed.pages for element in page.elements]
    return elements, [unread] if parsed.pictures else []


def _read_pages(content: bytes, kind: str, tika: Tika) -> tuple[list[Element], list[str]]:
    """Resim sayfaları birlikte okunur. Biri hata verirse sırada bekleyenler okunmaz."""
    written = parse_xhtml(tika.read(content), kind).pages if kind == ".pdf" else []
    with open_pages(content) as drawn:
        written += [Read() for _ in range(len(drawn) - len(written))]

        def read(number: int) -> tuple[list[Element], bool]:
            page = written[number - 1]
            with drawn.page(number) as drawing:
                if not drawing.needs_model(sum(map(len, page.text.split())), page.has_table):
                    order = drawing.order([block.written for block in page.blocks])
                    return [e for at in order for e in page.blocks[at].elements], True
                picture = drawing.image()
            return _seen(tika.look(picture), number, page)

        pool = ThreadPoolExecutor(PAGES_AT_ONCE)
        try:
            pages = list(pool.map(read, range(1, len(drawn) + 1)))
        finally:
            pool.shutdown(cancel_futures=True)
    missing = ", ".join(str(n) for n, (_, complete) in enumerate(pages, 1) if not complete)
    warnings = [f"Resim ya da tablo var, tam okunamadı: sayfa {missing}"] if missing else []
    return [element for elements, _ in pages for element in elements], warnings


def _seen(xhtml: bytes, number: int, page: Read) -> tuple[list[Element], bool]:
    """Resimden okunanlar ve sayfanın bütün okunup okunmadığı. Resim hiç okunamadıysa sayfanın
    yazısı kalır."""
    (seen,) = parse_xhtml(xhtml, ".png").pages
    if seen.text.strip() == _BLANK_PAGE:
        return [], True
    if seen.text.strip() == UNREAD_MARK:
        return page.elements, False
    known = numbers_in(page.text)
    elements = [
        replace(
            element,
            location=element.location.model_copy(update={"page": number}),
            level=None,  # Sayfanın tek başına görülen başlığının belgedeki düzeyi bilinmez.
            numbers_unconfirmed=not numbers_in(element.text) <= known,
        )
        for element in seen.elements
    ]
    return elements, UNREAD_MARK not in seen.text
