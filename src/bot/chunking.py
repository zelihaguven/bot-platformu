"""Öğeleri arama parçalarına dönüştürür."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import replace

from bot.document import (
    EMPTY_CELL,
    SECTION_SEPARATOR,
    Chunk,
    Element,
    ElementKind,
)
from bot.text import identifiers_in

CHUNK_MAX_CHARS = 900
_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?:;])\s+")
_IDENTITY_PAGE_SHARE = 0.6
_IDENTITY_MIN_PAGES = 3
_LETTER_RE = re.compile(r"[^\W\d_]")


def _split_long_text(text: str) -> list[str]:
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_BOUNDARY_RE.split(text):
        candidate = f"{current} {sentence}".strip()
        if len(candidate) <= CHUNK_MAX_CHARS:
            current = candidate
            continue
        if current:
            pieces.append(current)
        while len(sentence) > CHUNK_MAX_CHARS:
            cut = sentence.rfind(" ", 0, CHUNK_MAX_CHARS)
            cut = cut if cut > 0 else CHUNK_MAX_CHARS
            pieces.append(sentence[:cut])
            sentence = sentence[cut:].strip()
        current = sentence
    if current:
        pieces.append(current)
    return pieces


def _split_element(element: Element) -> list[Element]:
    if len(element.text) <= CHUNK_MAX_CHARS:
        return [element]
    return [replace(element, text=piece) for piece in _split_long_text(element.text)]


def _can_merge(group: Sequence[Element], next_element: Element) -> bool:
    if not group or group[0].location.page != next_element.location.page:
        return False
    length = sum(len(element.text) + 1 for element in group) + len(next_element.text)
    return length <= CHUNK_MAX_CHARS


def _merge_group(group: Sequence[Element]) -> Element:
    return Element(
        kind=ElementKind.TEXT,
        text=" ".join(element.text for element in group),
        location=group[0].location,
        numbers_unconfirmed=any(element.numbers_unconfirmed for element in group),
    )


_NUMBERED_HEADING_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,2})+)\.?\s+[A-ZÇĞİÖŞÜ]")


def numbered_depth(text: str) -> int | None:
    """Numaralı başlığın düzeyi: "4.3 Vendor Management" 2, "4.3.2 QA Scorecard" 3. Tek
    numara ("1. Hood crossover", "3 Kurulum") madde numarası olabilir; düzey vermez."""
    match = _NUMBERED_HEADING_RE.match(text.strip())
    return match.group(1).count(".") + 1 if match else None


HeadingPath = tuple[tuple[int, str], ...]
_ROOT_LEVEL = 0
_UNKNOWN_LEVEL = 99
_GENERIC_LEVEL = 100


def _next_path(
    path: HeadingPath, heading: Element, generic: AbstractSet[str] = frozenset()
) -> HeadingPath:
    """Düzeyi bilinen başlık kendi düzeyindeki ve altındaki başlıkların yerini alır.

    Düzeyi bilinmeyen başlıklar kardeştir, her biri öncekinin yerini alır: alt bölüm yalnız
    düzey kanıtıyla (Markdown, Excel) kurulur; sayfa okuyucusu düzey vermez,
    sıradaki başlığı öncekinin altına koymak kopuk parçaları ("FW") kök yapıyordu. Tek istisna
    kod taşıyan ilk başlıktır: belge başlığıdır, kök kalır, sonraki düzeysiz
    başlıklar onun altına girer (kod bölüm yolunda olmalı: kod dizini ve cevap denetimi onu
    bağlamdan okur); aynısı yeniden gelirse bölüm yalnız odur.

    generic: belgede birden çok kez geçen düzeysiz başlıklar ("Key expectations:" her seviyenin
    altında). Böyle başlık öncekinin yerini almaz, önceki ayırt edici başlığın altına girer
    ("Level 2: Growing · Key expectations:"); sonraki ayırt edici başlık ikisinin de
    yerini alır. Kök başlığın tekrarı bu kurala girmez.
    """
    if heading.level is not None:
        kept = tuple(item for item in path if item[0] < heading.level)
        return (*kept, (heading.level, heading.text))
    if (depth := numbered_depth(heading.text)) is not None:
        kept = tuple(item for item in path if item[0] < depth)
        return (*kept, (depth, heading.text))
    base = tuple(item for item in path if item[0] != _GENERIC_LEVEL)
    if heading.text in generic and base and heading.text not in (base[0][1], base[-1][1]):
        return (*base, (_GENERIC_LEVEL, heading.text))
    path = base
    if any(_ROOT_LEVEL < item[0] < _UNKNOWN_LEVEL for item in path):
        # Numaralı bölümün içindeki numarasız başlık, numaralı yolun altında kardeştir.
        kept = tuple(item for item in path if item[0] < _UNKNOWN_LEVEL)
        return (*kept, (_UNKNOWN_LEVEL, heading.text))
    if not path:
        return ((_ROOT_LEVEL if identifiers_in(heading.text) else _UNKNOWN_LEVEL, heading.text),)
    root = path[0]
    if root[0] == _UNKNOWN_LEVEL:
        return ((_UNKNOWN_LEVEL, heading.text),)
    return (root,) if heading.text == root[1] else (root, (_UNKNOWN_LEVEL, heading.text))


def _sectioned(elements: Sequence[Element]) -> list[tuple[Element, str]]:
    """Başlıkları bölüm yoluna çevirir, ardışık paragrafları birleştirir."""
    output: list[tuple[Element, str]] = []
    group: list[Element] = []
    path: HeadingPath = ()
    seen = Counter(e.text for e in elements if e.kind is ElementKind.HEADING and e.level is None)
    generic = {text for text, count in seen.items() if count > 1}

    def flush() -> None:
        if group:
            output.append((_merge_group(group), _section(path)))
            group.clear()

    for element in elements:
        if element.kind is ElementKind.HEADING:
            flush()
            path = _next_path(path, element, generic)
        elif element.kind is ElementKind.TEXT:
            for piece in _split_element(element):
                if not _can_merge(group, piece):
                    flush()
                group.append(piece)
        else:
            flush()
            output.append((element, _section(path)))
    flush()
    return output


def _section(path: HeadingPath) -> str:
    return SECTION_SEPARATOR.join(text for _, text in path)


def document_identity(chunks: Iterable[tuple[int | None, str, bool]]) -> str:
    """Belgenin ilk sayfasındaki, sayfalarının en az %60'ında (en az 3 sayfada) aynen yinelenen,
    harf taşıyan tablo hücreleri; ilk sayfadaki sırayla, " | " ile. Föyde
    ürün adı ve ürün kodu; sayfasız ya da bandı olmayan belgede boş.
    Her parçanın sayfası, metni ve tablo satırı olup olmadığı verilir."""
    pages: set[int] = set()
    cells: dict[str, set[int]] = {}
    for page, text, in_table in chunks:
        if page is None:
            continue
        pages.add(page)
        if not in_table:
            continue
        for cell in (cell.strip() for cell in text.split("|")):
            if cell != EMPTY_CELL and _LETTER_RE.search(cell):
                cells.setdefault(cell, set()).add(page)
    if not pages:
        return ""
    first, needed = min(pages), max(_IDENTITY_MIN_PAGES, _IDENTITY_PAGE_SHARE * len(pages))
    return " | ".join(cell for cell, on in cells.items() if first in on and len(on) >= needed)


def build_chunks(elements: Sequence[Element], title: str) -> list[Chunk]:
    parts = _sectioned(elements)
    identity = document_identity(
        (part.location.page, part.text, part.kind is ElementKind.TABLE_ROW) for part, _ in parts
    )
    return [
        Chunk(
            text=part.text,
            title=title,
            section=section,
            location=part.location,
            numbers_unconfirmed=part.numbers_unconfirmed,
            document_identity=identity,
        )
        for part, section in parts
    ]
