"""Hücre bağı: tablodan söylenen değer, cümlenin andığı satırın ve bedenin değeri olmalı.

Eski projeden (visual-agent-v2, `verification/qualifier.py`) taşındı; orada her kural
gösterilmiş bir yanlış değerden doğdu. Alıntı burada hep tek ve kesintisizdir, parçalı alıntı
kuralı yoktur.
Kurallardan biri tutmazsa cümle gösterilmez:

- Ad: başka bir tablo satırının çok sözcüklü adı ("Dış paça") cümlede geçiyorsa alıntılanan
  kaynakta da geçmeli.
- Varyant: değer bir beden, renk ya da yıl sütunundansa ("M: 40,0") sütunun adı cümlede ya da
  soruda geçmeli. Değer bütün sütunlarda aynıysa gerekmez.
- Yer: birden çok hücre alıntılandıysa adı anılan hücrenin kendi değeri söylenmeli.
- Tek renkli satır: satırın tek numaralı renk adı ("100: White // Red") alıntıda, cümlede ya da
  soruda geçmeli.
- Önekli etiket: belgede hem "Size Range" hem "Chart Size Range" varsa ikincinin değeri
  birincininmiş gibi söylenemez.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache, reduce

from bot.text import (
    UNIT_PATTERN,
    canonical_number,
    identifiers_in,
    normalized,
    turkish_lower,
    value_numbers,
)

_CELL_SEPARATOR = "|"
_LABEL_SEPARATOR = ": "
_MAX_LABEL_LENGTH = 80
_NUMBER_SEPARATOR = ":"
_MIN_NAME_WORDS = 2
_CODE_RE = re.compile(r"[A-ZÇĞİÖŞÜ0-9]{1,4}")
_PLAIN_NUMBER = r"[\d\s.,:/+\-−]+"
_PLAIN_NUMBER_RE = re.compile(_PLAIN_NUMBER)
# Sayısal değer birimiyle ya da işaretiyle de yazılır: "72,0 cm", "±0,5", "%5", "≥ 5 mm".
_NUMERIC_VALUE_RE = re.compile(rf"[±~≈≥≤<>%]?\s*{_PLAIN_NUMBER}(?:{UNIT_PATTERN})?", re.IGNORECASE)
_SLASHES_RE = re.compile(r"\s*(?:/\s*)+")
_SAME_VALUE = "sayı"
_NUMERIC_LABEL = "sayısal etiket"


def _norm(text: str) -> str:
    """Türkçe büyük-küçük harf ve ı/i farkı yok; "/ /", "//", " / " aynı."""
    return _SLASHES_RE.sub("/", normalized(turkish_lower(text, merge_dotless_i=True)))


@lru_cache(maxsize=4096)
def _pattern(name: str) -> re.Pattern[str]:
    """Sözcük sınırıyla: "m" "m.code" ya da "smt-4xlt" içinde eşleşmez; cümle sonu noktası olur."""
    return re.compile(rf"(?<![\w./-]){re.escape(name)}(?![\w/-]|\.\w)")


def _mentions(text: str, name: str) -> bool:
    return bool(name) and _pattern(name).search(text) is not None


def _says(text: str, name: str, numeric: bool) -> bool:
    """Salt sayısal etiket ("38") metinde ayrı bir sayı olarak geçmeli: "38,5" ya da "138" onu
    söylemez, "38,0" söyler (aynı sayı). Diğer adlar sözcük sınırıyla aranır."""
    if numeric:
        return canonical_number(name) in value_numbers(text)
    return _mentions(text, name)


def _read_as_label(value: str, group: Sequence["_Column"], sentence: str) -> bool:
    """Sayısal kardeşlerde bir hücrenin değeri başka bir kardeşin etiketine eşit olabilir
    ("36: 38 | 38: 40 | 40: 42"): cümledeki "40", 40 bedenin kendi değeri (42) de cümledeyse
    değer değil etikettir ("40 beden bel 42")."""
    number = canonical_number(value)
    return any(
        column.value != value
        and canonical_number(column.label) == number
        and _occurs(column.value, sentence)
        for column in group
    )


def _without(text: str, name: str) -> str:
    return _pattern(name).sub(lambda m: " " * len(m.group(0)), text) if name else text


def _shape(text: str) -> str:
    return re.sub(r"\d+", "9", re.sub(r"[^\W\d_]+", "a", text))


def _value_kind(value: str) -> str:
    return _SAME_VALUE if _NUMERIC_VALUE_RE.fullmatch(value) else _shape(value)


def _has_digit(text: str) -> bool:
    return any(c.isdigit() for c in text)


def _has_letter(text: str) -> bool:
    return any(c.isalpha() for c in text)


def _is_code(word: str) -> bool:
    return bool(_CODE_RE.fullmatch(word)) and _has_letter(word)


def _number_parts(label: str) -> set[str]:
    """Numaralı ad: "100: white/venom red" → "100", "white/venom red"."""
    number, separator, name = label.partition(_NUMBER_SEPARATOR)
    if separator and number.strip().isdigit():
        return {number.strip(), name.strip()} - {""}
    return set()


@dataclass(frozen=True)
class _Column:
    label: str
    value: str
    key: str | None
    parts: frozenset[str]


def _column(raw_label: str, raw_value: str) -> _Column:
    """Sütunun varyant grubu ve cümlede adı sayılan parçaları; etiket kaynaktaki yazımıyla."""
    label, value = _norm(raw_label), _norm(raw_value)
    words = raw_label.split()
    parts = {label} | _number_parts(label)
    key: str | None = None
    numbered = _has_digit(label) and _has_letter(label)
    if numbered or (len(words) == 1 and _is_code(words[0])):
        key = _shape(label)
    elif len(words) > 1 and _is_code(words[-1]):
        key = _norm(" ".join(words[:-1]))
        parts.add(_norm(words[-1]))
    elif label.isdigit() and _value_kind(value) == _SAME_VALUE:
        # Sayısal beden ya da yıl sütunu ("38: 72,0", "2024: 120"): değerin hangi sütundan
        # geldiği söylenmeli (Kural C'nin 1. sınırı). Değeri sayı olmayan hücre
        # ("001: Black // White") numaralı addır; onu başlık satırı kuralı görür.
        key = _NUMERIC_LABEL
    return _Column(label, value, key, frozenset(parts))


def labeled_cells(line: str, last: bool = False) -> list[tuple[str, str]]:
    """Satırın "Başlık: değer" hücreleri. last: başlığın kendisinde ": " olabilir
    ("100: White // Venom Red: Venom Red 690"); değer son ": "den sonrasıdır."""
    cells = []
    for part in line.split(_CELL_SEPARATOR):
        split = part.strip().rpartition if last else part.strip().partition
        label, separator, value = split(_LABEL_SEPARATOR)
        if separator and len(label) <= _MAX_LABEL_LENGTH:
            cells.append((label.strip(), value.strip()))
    return cells


def _columns(line: str) -> list[_Column]:
    return [_column(label, value) for label, value in labeled_cells(line, last=True) if value]


@dataclass(frozen=True)
class Names:
    """Cevap başına bir kez hesaplanır."""

    names: tuple[tuple[str, re.Pattern[str]], ...]
    """Kaynakların tablo satırlarındaki çok sözcüklü adlar, en uzunu önce."""
    numbered_headers: frozenset[str]
    asked: str
    talk: str
    """Soru ve öncesi."""


def quotes_row(quote: str, line: str) -> bool:
    """Alıntı satırda kesintisiz geçiyor ya da aradaki hücreleri atlayıp satırın bütün hücrelerini
    sırayla sayıyor: "Ebat: Bel | S: 38 | M: 40" satırından "Ebat: Bel | M: 40"."""
    if _norm(quote) in _norm(line):
        return True
    cells = iter([_norm(cell) for cell in line.split(_CELL_SEPARATOR)])
    parts = [_norm(part) for part in quote.split(_CELL_SEPARATOR)]
    # `in` yineleyiciyi ilerletir: parçalar aynı sırayla aranır.
    return len(parts) > 1 and all(part and part in cells for part in parts)


def table_labels(rows: Iterable[str]) -> dict[str, frozenset[str]]:
    """Tablo satırlarının etiket–değer çiftleri ({etiket: değerler}; Kural E)."""
    labels: dict[str, set[str]] = {}
    for row in rows:
        for line in row.splitlines():
            for label, value in _label_pairs(line):
                labels.setdefault(label, set()).add(_norm(value))
    return {label: frozenset(values) for label, values in labels.items()}


def names_in(texts: Iterable[str], asked: str, earlier: str = "") -> Names:
    """texts: modele giden bütün kaynaklar. asked: yalnız kullanıcının bu turda yazdığı; modelin
    tamamladığı soru sayılmaz, yoksa modelin uydurduğu beden değeri haklı çıkarırdı."""
    names: set[str] = set()
    headers: set[str] = set()
    for line in _table_lines(texts):
        cells = [_norm(cell) for cell in line.split(_CELL_SEPARATOR) if cell.strip()]
        columns = _columns(line)
        # Ölçünün adı değer tarafında olabilir ("Ebat: Dış paça"); rakamsız değer ad sayılır.
        found = {*cells, *(c.label for c in columns)}
        found |= {c.value for c in columns if not _has_digit(c.value)}
        found |= {part for text in set(found) for part in _number_parts(text)}
        names |= {t for t in found if len(t.split()) >= _MIN_NAME_WORDS and _has_letter(t)}
        numbered = [cell for cell in cells if _has_digit(cell) and _has_letter(cell)]
        shapes = [_shape(cell) for cell in numbered]
        headers |= {
            cell for cell, shape in zip(numbered, shapes, strict=True) if shapes.count(shape) > 1
        }
    ordered = sorted(names, key=len, reverse=True)
    return Names(
        tuple((name, _pattern(name)) for name in ordered),
        frozenset(headers),
        _norm(asked),
        _norm(f"{earlier} {asked}"),
    )


def _table_lines(texts: Iterable[str]) -> list[str]:
    return [line for text in texts for line in text.splitlines() if _CELL_SEPARATOR in line]


def _foreign_names(sentence: str, own: str, known: Names) -> list[str]:
    """Cümlede en uzun eşleşen adlar; kısa ad uzun adın içindeyse ayrıca sayılmaz."""
    text, foreign = sentence, []
    for name, pattern in known.names:
        match = pattern.search(text)
        if match is None:
            continue
        text = text[: match.start()] + " " * (match.end() - match.start()) + text[match.end() :]
        if pattern.search(own) is None:
            foreign.append(name)
    return foreign


def _occurs(value: str, sentence: str, without_unit: bool = False) -> bool:
    """without_unit: birimli ya da işaretli değer ("38,0 cm", "±0,5") sayısı cümledeyse geçmiş
    sayılır; cümle birimi ya da işareti düşürmüş olabilir. Yalnız beden denetimi böyle arar."""
    numbers = value_numbers(value)
    numeric = _NUMERIC_VALUE_RE if without_unit else _PLAIN_NUMBER_RE
    if numbers and numeric.fullmatch(value):
        return numbers <= value_numbers(sentence)
    return _mentions(sentence, value)


def _variant_groups(line: str, headers: frozenset[str]) -> list[list[_Column]]:
    """Satırdaki varyant grupları: aynı gruptan etiket ve aynı türde değer taşıyan kardeşler;
    satırda tek kalan ama başlık satırında numaralı ad olan sütun da varyanttır."""
    columns = _columns(line)
    groups: dict[tuple[str, str], list[_Column]] = {}
    for column in columns:
        if column.key is not None:
            groups.setdefault((column.key, _value_kind(column.value)), []).append(column)
    found = [group for group in groups.values() if len({c.label for c in group}) > 1]
    grouped = {column for group in found for column in group}
    return found + [[c] for c in columns if c.label in headers and c not in grouped]


def _missing_variants(sentence: str, lines: Sequence[str], known: Names) -> list[str]:
    missing: set[str] = set()
    for line in lines:
        for group in _variant_groups(line, known.numbered_headers):
            if len(group) > 1 and len({c.value for c in group}) == 1:
                continue  # bütün varyantlarda aynı değer
            numeric = group[0].key == _NUMERIC_LABEL
            for value in {c.value for c in group if _occurs(c.value, sentence, True)}:
                if numeric and _read_as_label(value, group, sentence):
                    continue
                # "SM 24 1/2" cümlesi yandaki "XS: 24" hücresinin değerini söylemez.
                longer = (c.value for c in group if c.value.startswith(f"{value} "))
                if not _occurs(value, reduce(_without, longer, sentence), True):
                    continue
                # Değerin kendisi ad sayılmaz: "Black 001"deki 001 renk yolunu söylemez.
                rest = _without(sentence, value)
                owners = [c for c in group if c.value == value]
                named = any(
                    _says(text, part, numeric)
                    for column in owners
                    for part in column.parts
                    for text in (rest, known.asked)
                )
                if not named:
                    missing.update(c.label for c in owners)
    return sorted(missing)


def _misplaced_values(sentence: str, quote: str) -> list[str]:
    """Cümle bir değer hücresinin adını anıp o hücrenin değerini söylemiyor, alıntının
    başka hücresinin değerini söylüyorsa o değerler.

    Yalnız değeri rakamlı hücre "adı anılan" sayılır: "Beden: S | Etiket kodu: ETK-6154"
    satırında "S beden" bir anahtardır, değer hücresi değil. Adı anılan hücrenin kendi değeri de
    cümledeyse başka hücrenin değeri yan bilgidir ("M beden 40,0, tolerans 1,0"). Adı anılan
    hücrelerin değerleri adlarının yanında olmalı: ad-değer ya da değer-ad sırasıyla okunur
    ("S 40,0, M 38,0" S: 38,0 iken iki değeri de söyler ama yerleri değişmiştir)."""
    cells = [c for c in _columns(quote) if _has_digit(c.value)]
    if len(cells) < 2:
        return []
    stated = [c for c in cells if _occurs(c.value, sentence)]
    rest = sentence
    for cell in stated:
        rest = _without(rest, cell.value)
    named = [c for c in cells if any(_mentions(rest, part) for part in c.parts)]
    own = [c for c in named if c in stated]
    if not named or (own and _beside_names(sentence, rest, own)):
        return []
    return sorted({c.value for c in stated})


def _beside_names(sentence: str, rest: str, cells: Sequence[_Column]) -> bool:
    """Her değer okuma yönünde kendinden önceki en yakın adın hücresine ait: ileri okuma ad-değer,
    geri okuma değer-ad sırasıdır. Değeri adın konumunda geçen sayı ("38 beden") ad sayılır.
    Bir konum birden çok hücrenin değeri olabilir ("24", "24 1/2"in başı; aynı değerli iki
    hücre): o konumda adın hücresi sahiplerden biriyse yer doğrudur."""
    names = [(m, c) for c in cells for p in c.parts for m in _pattern(p).finditer(rest)]
    owners: dict[int, list[_Column]] = {}
    for cell in cells:
        for m in _value_matches(cell.value, sentence):
            if not any(n.start() <= m.start() < n.end() for n, _ in names):
                owners.setdefault(m.start(), []).append(cell)
    marks = [(m.start(), [c], False) for m, c in names]
    marks += [(start, found, True) for start, found in owners.items()]
    for backward in (False, True):
        owner: _Column | None = None
        for _, found, is_value in sorted(marks, key=lambda mark: mark[0], reverse=backward):
            if is_value and owner not in found:
                break
            owner = owner if is_value else found[0]
        else:
            return True
    return False


def _value_matches(value: str, sentence: str) -> list[re.Match[str]]:
    """Değerin cümledeki yerleri; salt sayı değer aynı sayıyla eşleşir ("38" "38,0"ı söyler)."""
    numbers = value_numbers(value)
    if numbers and _PLAIN_NUMBER_RE.fullmatch(value):
        found = re.finditer(r"\d+(?:[.,]\d+)*", sentence)
        return [m for m in found if numbers >= (said := value_numbers(m.group(0))) and said]
    return list(_pattern(value).finditer(sentence))


_VARIANT_LABEL_RE = re.compile(r"\d+\s*:\s*(?P<name>.*[^\W\d_].*)")


def _names_own(text: str, name: str, known: Names) -> bool:
    """Ad metinde kendi başına geçiyor: onu içeren daha uzun bir kaynak adının ("Off White")
    parçası olarak geçmesi sayılmaz."""
    for longer, pattern in known.names:
        if len(longer) > len(name) and _mentions(longer, name):
            text = pattern.sub(lambda m: " " * len(m.group(0)), text)
    return _mentions(text, name)


def _unquoted_variants(sentence: str, quote: str, lines: Sequence[str], known: Names) -> list[str]:
    """Satırdaki tek numaralı adlı hücre ("100: White // Racer Red") hiçbir yerde anılmıyor."""
    missing = []
    for line in lines:
        labels = [label for label, _ in labeled_cells(line, last=True)]
        matches = [match for label in labels if (match := _VARIANT_LABEL_RE.fullmatch(label))]
        if len(matches) != 1:
            continue
        name = _norm(matches[0]["name"])
        said = any(_names_own(text, name, known) for text in (sentence, known.asked))
        if not said and _norm(matches[0].group(0)) not in quote:
            missing.append(matches[0].group(0))
    return missing


_MAX_LABEL_WORDS = 6


def _label_pairs(line: str) -> list[tuple[str, str]]:
    """Tablo satırının (etiket, değer) çiftleri: "Etiket: değer" hücreleri ve form satırında
    ("Sub Category | Sportstyle | Size Range | XS-4XL") yan yana her iki hücre. Hiza varsayılmaz:
    tek sayıda başlık hücresi çiftleri kaydırmasın. Fazladan çıkan çift yalnız gizleme yönünde
    etkiler. Etiket rakamsız ve kısadır."""
    cells = [cell.strip() for cell in line.split(_CELL_SEPARATOR)]
    # "Etiket: değer" hücresi form satırında etiket sayılmaz; kendi çifti labeled_cells'ten gelir.
    adjacent = [
        (left, right) for left, right in zip(cells, cells[1:], strict=False) if ":" not in left
    ]
    pairs = labeled_cells(line) + adjacent
    return [
        (_norm(label), value)
        for label, value in pairs
        if _has_letter(label)
        and not _has_digit(label)
        and len(label.split()) <= _MAX_LABEL_WORDS
        and value.strip()
    ]


def _value_said(value: str, sentence: str) -> bool:
    """Cümle hücrenin değerini söylüyor: değerin tamamı, içindeki bir kod ("XS-5XL") ya da
    bütün sayıları."""
    numbers = value_numbers(value)
    return (
        _mentions(sentence, _norm(value))
        or any(_mentions(sentence, _norm(code)) for code in identifiers_in(value))
        or (bool(numbers) and numbers <= value_numbers(sentence))
    )


def _prefixed_label_values(
    sentence: str,
    quote: str,
    lines: Sequence[str],
    known: Names,
    labels: Mapping[str, frozenset[str]],
) -> list[str]:
    """Söylenen değer önekli bir etiketin ("Chart Size Range") hücresinden geliyor, belgede öneksiz
    etiketin ("Size Range") başka bir değeri var ve ne cümle ne soru öneki anıyor."""
    found: set[str] = set()
    for label, value in (pair for line in lines for pair in _label_pairs(line)):
        own = _norm(value)
        # Alıntı etiket hücresini ya da yalnız değer hücresini taşıyabilir.
        if not (label in quote or own in quote) or not _value_said(value, sentence):
            continue
        words = label.split()
        shorter = (" ".join(words[k:]) for k in range(1, len(words)))
        base = next((s for s in shorter if labels.get(s, frozenset()) - {own}), None)
        if base is None:
            continue
        # Önek tek başına yetmez ("Measurement Chart" hücresindeki "chart"): etiketin ilk
        # sözcüğüyle birlikte ("chart size") ya da tam etiket geçmeli.
        prefix = " ".join(words[: len(words) - len(base.split())])
        names = (f"{prefix} {base.split()[0]}", label)
        if not any(_mentions(text, n) for text in (sentence, known.asked) for n in names):
            found.add(label)
    return sorted(found)


def cell_bond_problems(
    text: str, quote: str, source: str, known: Names, labels: Mapping[str, frozenset[str]]
) -> list[str]:
    """labels: kaynağın belgesindeki bütün tablo satırlarının etiketleri (`table_labels`)."""
    lines = [line for line in _table_lines([source]) if quotes_row(quote, line)]
    sentence, quote = _norm(text), _norm(quote)
    found = {
        "cümlede başka satırın adı": _foreign_names(sentence, _norm(source), known),
        "değerin hangi bedene ya da renge ait olduğu yazmıyor": _missing_variants(
            sentence, lines, known
        ),
        "değer cümlede adı geçen hücrenin değil": _misplaced_values(sentence, quote),
        "satırın renk adı anılmıyor": _unquoted_variants(sentence, quote, lines, known),
        "değer benzer adlı başka bir alanın": _prefixed_label_values(
            sentence, quote, lines, known, labels
        ),
    }
    return [f"{reason}: {', '.join(values)}" for reason, values in found.items() if values]
