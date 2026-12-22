"""Yalnız resimde duran satırın sayfadaki yerini bulur: bilgisayarda çalışan bir yazı tanıyıcı
yazıların yerini verir, parçanın metni onlarla eşleştirilir. Tanıyıcının okuduğu değerler hiçbir
yerde kullanılmaz; kesirleri sık bozar."""

import re
import threading
from collections import Counter, defaultdict
from collections.abc import Callable, Container, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from rapidocr import RapidOCR

from bot.document import Chunk, ChunkKind
from bot.reading import Area, open_page
from bot.text import canon_chars

_MIN_FOUND = 0.6
"""Satırın ağırlıkça en az bu kadarı o yerde okunmuş olmalı."""
_MIN_LEAD = 0.15
"""En iyi yer ikinciden en az bu kadar iyi olmalı; benzer iki satırdan biri seçilmez."""
_SHORT_NUMBER = 0.03
"""Kesirler ve tek haneli değerler yerel okumada sık bozulur ("16 1/2" yerine "1612"); satırı
bulmada payları küçüktür."""
_MAX_LINES = 20
_WORD_RE = re.compile(r"\w+")


@dataclass(frozen=True)
class Written:
    """Sayfa resminde yan yana duran sözcükler; kenarlar sayfanın boyuna oranla."""

    text: str
    left: float
    top: float
    right: float
    bottom: float


type FindWriting = Callable[[bytes], list[Written]]


def find_writing(image: bytes) -> list[Written]:
    """Resimdeki yazılar ve yerleri. Hiçbir şey dışarı gitmez; model paketin içindedir."""
    with _RECOGNIZING:
        found = _recognizer()(image, use_cls=False)
    if found.boxes is None or found.txts is None:
        return []
    height, width = found.img.shape[:2]
    return [
        Written(
            text,
            float(corners[:, 0].min() / width),
            float(corners[:, 1].min() / height),
            float(corners[:, 0].max() / width),
            float(corners[:, 1].max() / height),
        )
        for corners, text in zip(found.boxes, found.txts, strict=True)
    ]


def place_chunks(
    path: Path, chunks: Sequence[Chunk], writing_in: FindWriting = find_writing
) -> list[Area | None]:
    """Metin katmanında durmayan parçaların yeri. Metin katmanındakinin yeri kaynak açılınca
    cümlesi cümlesine bulunur; onda ve emin olunamayanda None."""
    places: list[Area | None] = [None] * len(chunks)
    if path.suffix.lower() != ".pdf":
        return places
    by_page: defaultdict[int, list[int]] = defaultdict(list)
    for index, chunk in enumerate(chunks):
        if chunk.location.page is not None:
            by_page[chunk.location.page].append(index)
    file = path.read_bytes()
    for number, indexes in by_page.items():
        with open_page(file, number) as page:
            layer = Counter(_words(page.text()))
            pictured = [i for i in indexes if not _mostly(_words(chunks[i].text), layer)]
            writing = writing_in(page.image()) if pictured else []
        for index, place in zip(
            pictured, locate([chunks[i] for i in pictured], writing), strict=True
        ):
            places[index] = place
    return places


def locate(chunks: Sequence[Chunk], writing: Sequence[Written]) -> list[Area | None]:
    lines = _lines(writing)
    on_page = Counter(word for line in lines for word in set(_words(_joined(line))))
    return [_place(chunk, lines, on_page) for chunk in chunks]


_RECOGNIZING = threading.Lock()


@cache
def _recognizer() -> Any:
    return RapidOCR(params={"Global.log_level": "warning"})


def _place(chunk: Chunk, lines: Sequence[Sequence[Written]], on_page: Counter[str]) -> Area | None:
    """Üst üste birkaç satırlık pencerelerden, parçayla sözcükleri en çok örtüşeni. Sayfada az
    geçen sözcük daha ağırdır: satırı ayıran beden değil, ölçünün adı ve kodudur."""

    cells = _cells(chunk)
    wanted = Counter(word for cell in cells for word in _words(cell))

    def weight(words: Counter[str]) -> float:
        return sum(
            count * (_SHORT_NUMBER if _is_short(word) else 1) / max(on_page[word], 1)
            for word, count in words.items()
        )

    counted = [Counter(_words(_joined(line))) for line in lines]
    total = weight(wanted)
    scored: list[tuple[float, float, int, int]] = []
    for first in range(len(lines)):
        window: Counter[str] = Counter()
        for last in range(first, min(first + _MAX_LINES, len(lines))):
            window += counted[last]
            found = weight(window & wanted)
            if found:
                scored.append((2 * found / (total + weight(window)), found / total, first, last))
    if not scored:
        return None
    score, found, first, last = max(scored)
    apart = [other for other, _, start, end in scored if end < first or start > last]
    if found < _MIN_FOUND or score - max(apart, default=0) < _MIN_LEAD:
        return None
    return _spread([part for line in lines[first : last + 1] for part in line], cells)


def _spread(parts: Sequence[Written], cells: Sequence[str]) -> Area | None:
    """Parçanın yazıları. Kısa sayı komşu satırda da geçebilir; yalnız parçanın sözcükleriyle aynı
    hizadaysa katılır."""
    wanted = {word for cell in cells for word in _words(cell)}
    known = wanted | {re.sub(r"\D", "", cell) for cell in cells}  # "6 1/2" bitişik okunabilir: 612
    own = [part for part in parts if _mostly(_words(part.text), known)]
    if not own:
        return None
    named = [part for part in own if any(_names(word, wanted) for word in _words(part.text))]
    if not named:
        return _around(own)
    top, bottom = min(part.top for part in named), max(part.bottom for part in named)
    return _around([part for part in own if top <= (part.top + part.bottom) / 2 <= bottom])


def _lines(writing: Sequence[Written]) -> list[list[Written]]:
    """Aynı hizadaki yazılar bir satırdır."""
    lines: list[list[Written]] = []
    for part in sorted(writing, key=lambda part: part.top + part.bottom):
        middle = (part.top + part.bottom) / 2
        if lines and lines[-1][0].top <= middle <= lines[-1][0].bottom:
            lines[-1].append(part)
        else:
            lines.append([part])
    return lines


def _around(parts: Sequence[Written]) -> Area:
    left, top = min(part.left for part in parts), min(part.top for part in parts)
    right, bottom = max(part.right for part in parts), max(part.bottom for part in parts)
    return Area(left, top, right - left, bottom - top)


def _cells(chunk: Chunk) -> list[str]:
    """Tablo satırında sütun adları satırın kendisinde yazmaz, tablonun başında yazar."""
    if chunk.kind != ChunkKind.TABLE_ROW:
        return [chunk.text]
    cells = [cell.partition(": ") for cell in chunk.text.split(" | ")]
    return [value or name for name, _, value in cells]


def _joined(parts: Sequence[Written]) -> str:
    return " ".join(part.text for part in parts)


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(canon_chars(text).casefold())


def _mostly(words: Sequence[str], known: Container[str]) -> bool:
    return sum(word in known for word in words) * 2 > len(words)


def _names(word: str, wanted: Container[str]) -> bool:
    return word in wanted and not _is_short(word)


def _is_short(word: str) -> bool:
    return word.isdigit() and len(word) < 3
