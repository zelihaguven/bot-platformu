"""Öğeleri arama parçalarına dönüştürür."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from collections.abc import Set as AbstractSet

from bot.document import (
    EMPTY_CELL,
    SECTION_SEPARATOR,
    Box,
    Chunk,
    ChunkKind,
    DocumentMeta,
    Element,
    ElementKind,
    SourceLocation,
)
from bot.text import contains_token, identifiers_in

CHUNK_MAX_CHARS = 900
_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?:;])\s+")
_IDENTITY_PAGE_SHARE = 0.6
_IDENTITY_MIN_PAGES = 3
_LETTER_RE = re.compile(r"[^\W\d_]")
_STANDALONE_KINDS = {
    ElementKind.TABLE_ROW: ChunkKind.TABLE_ROW,
    ElementKind.CODE: ChunkKind.CODE,
    ElementKind.FIGURE: ChunkKind.FIGURE,
}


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
    return [
        Element(
            element.kind,
            piece,
            element.location,
            element.numbers_unconfirmed,
            tuple(token for token in element.ocr_uncertain if contains_token(piece, token)),
        )
        for piece in _split_long_text(element.text)
    ]


def _can_merge(group: Sequence[Element], next_element: Element) -> bool:
    if not group or group[0].location.page != next_element.location.page:
        return False
    length = sum(len(element.text) + 1 for element in group) + len(next_element.text)
    return length <= CHUNK_MAX_CHARS and not _shares_uncertain(group, next_element)


def _shares_uncertain(group: Sequence[Element], next_element: Element) -> bool:
    """Parçanın işaretleri bütün parçaya uygulanır: bir öğede belirsiz okunan sözcük komşu
    öğede doğru okunmuşsa birleşince orada da gizlenirdi ("KIDS"). Böyle öğeler ayrı kalır."""
    return any(
        contains_token(other.text.casefold(), token.casefold())
        for a, b in ((group, [next_element]), ([next_element], group))
        for element in a
        for token in element.ocr_uncertain
        for other in b
    )


def _merge_group(group: Sequence[Element]) -> Element:
    first = group[0].location
    boxes = tuple(box for element in group for box in element.location.boxes)
    return Element(
        kind=ElementKind.TEXT,
        text=" ".join(element.text for element in group),
        location=SourceLocation(page=first.page, boxes=boxes, sheet=first.sheet, row=first.row),
        numbers_unconfirmed=any(element.numbers_unconfirmed for element in group),
        ocr_uncertain=tuple(token for element in group for token in element.ocr_uncertain),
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


def _sectioned_chunks(elements: Iterable[Element]) -> list[tuple[Element, str, tuple[str, ...]]]:
    """Başlıkları bölüm yoluna çevirir, ardışık paragrafları birleştirir. Bölüm yolundaki
    başlıkların belirsiz okunan değerleri de döner: başlık parça olmadığı için bölüm adında
    kalan belirsiz kod ("iABC-1234") yoksa cümlede doğrulanmış geçebilirdi."""
    output: list[tuple[Element, str, tuple[str, ...]]] = []
    group: list[Element] = []
    path: HeadingPath = ()
    heading_uncertain: dict[str, tuple[str, ...]] = {}
    page_headings: dict[int | None, list[_PlacedHeading]] = {}
    elements = list(elements)
    seen = Counter(e.text for e in elements if e.kind is ElementKind.HEADING and e.level is None)
    generic = {text for text, count in seen.items() if count > 1}

    def uncertain_of(of: HeadingPath) -> tuple[str, ...]:
        return tuple(
            dict.fromkeys(token for _, text in of for token in heading_uncertain.get(text, ()))
        )

    def flush() -> None:
        if group:
            merged = _merge_group(group)
            output.append((merged, _section(path), _outside(merged, uncertain_of(path))))
            group.clear()

    for element in elements:
        if element.kind is ElementKind.HEADING:
            flush()
            before, path = path, _next_path(path, element, generic)
            heading_uncertain[element.text] = element.ocr_uncertain
            placed = page_headings.setdefault(element.location.page, [])
            placed.append((_page_box(element), before, path))
        elif element.kind is ElementKind.TEXT:
            for piece in _split_element(element):
                if not _can_merge(group, piece):
                    flush()
                group.append(piece)
        else:
            flush()
            own = path
            if element.kind is ElementKind.TABLE_ROW:
                own = _table_row_path(path, element, page_headings.get(element.location.page, []))
            section = SECTION_SEPARATOR.join(p for p in (_section(own), element.context) if p)
            output.append((element, section, _outside(element, uncertain_of(own))))
    flush()
    return output


def _outside(element: Element, tokens: Sequence[str]) -> tuple[str, ...]:
    """Bölüm adının rakamsız belirsiz sözcükleri yalnız parçanın kendi metninde geçmiyorsa
    parçaya geçer: metinde geçen aynı sözcük o metinde okunmuştur (belirsizse öğenin kendi
    işaretidir); başlığın "KIDS" işareti bölümün her parçasını gizliyordu. Rakamlı değerler her
    zaman geçer: başlıktaki belirsiz "12" metindeki başka bir "12" yüzünden açılmamalı."""
    return tuple(
        token
        for token in tokens
        if any(ch.isdigit() for ch in token) or not contains_token(element.text, token)
    )


def _section(path: HeadingPath) -> str:
    return SECTION_SEPARATOR.join(text for _, text in path)


_PlacedHeading = tuple[Box | None, HeadingPath, HeadingPath]
"""Sayfadaki başlık: kutusu, kendisinden önceki ve sonraki bölüm yolu."""


def _page_box(element: Element) -> Box | None:
    page = element.location.page
    return next((box for box in element.location.boxes if box.page == page), None)


def _row_path(path: HeadingPath, row: Element, headings: Sequence[_PlacedHeading]) -> HeadingPath:
    """Tablo satırının bölümü: aynı sayfada satırın üstünde başlayan ve yatayda satırla örtüşen
    en yakın başlığın yolu. Yan yana tablolarda okuma sırası başlıkları önce, tabloları sonra
    verebilir; son başlık öbür tablonun başlığıdır. Üstünde örtüşen başlık yoksa
    sayfanın başlıkları devralınmaz: yol sayfadaki ilk başlıktan öncekidir (başlıksız satırda
    bölümsüz). Satırın ya da sayfadaki bir başlığın kutusu yoksa (Markdown, Excel) bölüm
    okuma sırasındaki son başlıktır."""
    box = _page_box(row)
    if box is None or not headings or any(heading is None for heading, _, _ in headings):
        return path
    above = [
        (heading, after)
        for heading, _, after in headings
        if heading is not None
        and heading.top < box.top
        and heading.left < box.right
        and box.left < heading.right
    ]
    if above:
        return max(above, key=lambda item: item[0].bottom)[1]
    # Sayfa başındaki başlıksız satır (bilgi bloğu, form) önceki sayfanın tablosunun devamı
    # değildir; önceki sayfanın bölümünü devralmaz.
    # Başlıklı satır ("Başlık: değer") tablonun devamı olabilir, devralır.
    inherited = headings[0][1]
    return _root_only(inherited) if _headerless(row) else inherited


def _table_row_path(
    path: HeadingPath, row: Element, placed: Sequence[_PlacedHeading]
) -> HeadingPath:
    """Sayfada başlık görülmeden gelen başlıksız satır (bilgi bloğu, form) önceki sayfanın
    bölümünü devralmaz. Başlıklı satır önceki sayfadaki tablonun devamı olabilir, devralır."""
    if not placed and _page_box(row) is not None and _headerless(row):
        return _root_only(path)
    return _row_path(path, row, placed)


def _headerless(row: Element) -> bool:
    return not any(": " in cell for cell in row.text.split(" | "))


def _root_only(path: HeadingPath) -> HeadingPath:
    """Kod taşıyan kök başlık kalır: kod dizini ve cevap denetimi onu bölümden okur."""
    return path[:1] if path and path[0][0] == _ROOT_LEVEL else ()


def _location(element: Element, section: str) -> SourceLocation:
    """Sayfası ve sayfa adı olmayan kaynağın konumu bölüm yoludur."""
    location = element.location
    if location.page is None and location.sheet is None and section:
        return location.model_copy(update={"section": section})
    return location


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


def build_chunks(elements: Iterable[Element], meta: DocumentMeta) -> list[Chunk]:
    chunks = [
        Chunk(
            chunk_id=f"{meta.doc_id}:{index}",
            doc_id=meta.doc_id,
            kind=_STANDALONE_KINDS.get(element.kind, ChunkKind.TEXT),
            text=element.text,
            title=meta.title,
            section=section,
            location=_location(element, section),
            ocr_uncertain=tuple(dict.fromkeys((*element.ocr_uncertain, *section_uncertain))),
            numbers_unconfirmed=element.numbers_unconfirmed,
            table_note=element.context,
        )
        for index, (element, section, section_uncertain) in enumerate(_sectioned_chunks(elements))
    ]
    identity = document_identity(
        (chunk.location.page, chunk.text, chunk.kind is ChunkKind.TABLE_ROW) for chunk in chunks
    )
    if not identity:
        return chunks
    return [chunk.model_copy(update={"document_identity": identity}) for chunk in chunks]
