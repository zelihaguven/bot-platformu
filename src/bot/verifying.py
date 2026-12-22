"""Cümlenin kaynağıyla denetimi: alıntı, sayı, birim, tolerans, tablo satırı ve yokluk iddiası."""

import re
from collections import Counter
from collections.abc import Mapping

from bot.cell_bond import Names, cell_bond_problems, labeled_cells, quotes_row
from bot.text import (
    TOLERANCE_RE,
    canon_chars,
    canonical_number,
    codes_in,
    fold_identifier,
    header_units,
    identifiers_in,
    measures_in,
    numbers_in,
    plus_minus_numbers,
    turkish_lower,
    value_numbers,
    whole_values,
)

_NAMED_NUMBER_RE = re.compile(r"([^\W\d_]+)\s+(\d+)(?![\w.,/]\w)")
_LEADING_NUMBER_RE = re.compile(r"\d{5,}(?![\d.,])")
_WORD_NUMBERS = {
    word: str(number)
    for words in (
        "üç dört beş - yedi sekiz dokuz - onbir oniki",
        "three four five six seven eight nine ten eleven twelve",
    )
    for number, word in enumerate(words.split(), start=3)
    if word != "-"
}
"""Yazıyla sayılar. Başka anlamı da olanlar yoktur: "her iki yan", "kol altı", "on"."""
_FOREIGN_SCRIPT_RE = re.compile(r"[Ͱ-ϿЀ-ӿ؀-ۿ\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_NEGATED = (
    r"(?:m[ae](?!d[ıi]kç|d[ıi]ğ[ıi]\s+(?:sürece|takdirde)|d[ıi]ğ[ıi]nde(?!n)|m[ıi]ş(?:se|sa)"
    r"|d[ıi]y(?:se|sa))[mdy]\w*|m[ıiuü]yor\w*)"
)
"""Türkçe olumsuzluk eki ve ardından gelen ek: -memiş, -medi, -meyen, -miyor. Olumlu
"belirtilmiş", "belirtilmekte", ad olan "belirtilmesi", genel yasak bildiren geniş zaman
("izin verilmez", "yapılamaz") ve koşul ("aksi belirtilmedikçe", "-mediği sürece",
"-mediği takdirde", "-mediğinde", "-memişse", "-mediyse": unless) bu kalıba girmez.
Gerekçe bildiren "-mediğinden" yokluk iddiasıdır."""
_ABSENCE_RE = re.compile(
    rf"\b(?:belirtil|yer\s+al|bulun|geç|tanımlan|açıklan){_NEGATED}"
    r"|\bbulunam[aı]\w*"
    r"|\bmevcut\s+değil\w*"
    r"|\b(?:bilgi|kayıt|veri|değer)\w*\s+yok\w*"
    r"|\bnot\s+(?:specified|mentioned|stated|provided|given|indicated|listed|included|found"
    r"|available|defined|documented)\b"
    r"|\b(?:does|do|did)\s+not\s+(?:specify|mention|state|provide|include|contain|indicate|list)\b"
    r"|\bno\s+(?:information|mention|data|record)\b"
    r"|\bunspecified\b"
)
"""Belgenin bir şeyi içermediğini söyleyen kalıplar (dil düzeyi, Türkçe ve İngilizce)."""
_SOURCE_TALK_RE = re.compile(
    r"\b(?:kaynak(?:lar)?[dt]a|belge(?:ler)?de|dok[uü]man(?:lar)?da)\b"
    r"|\b(?:the|this|these)\s+(?:documents?|sources?)\b"
)
"""Cümlenin belgenin içeriğini değil, belgenin kendisini anlattığını gösteren sözler."""


def problems(
    text: str,
    quote: str,
    source: str,
    title: str,
    section: str,
    known: Names,
    labels: Mapping[str, frozenset[str]],
) -> list[str]:
    """Cümle neden gösterilemez; boşsa gösterilir. section: kaynağın bölüm adı.
    labels: belgenin tablo etiketleri."""
    if not text.strip() or not is_quoted(quote, source):
        return ["alıntı kaynakta yok"]
    # Cümle belgeyi adıyla anabilir; adın dışında kalan her sayı alıntıda geçmelidir.
    said, evidence = _plain(text).replace(_plain(title), " "), _plain(quote)
    found = []
    backed = value_numbers(evidence) | _own_label_numbers(said, quote, source, known)
    backed |= _asked_names(said, title, section, known)
    if not value_numbers(said) <= backed or not _word_numbers(said) <= backed | _word_numbers(
        evidence
    ):
        found.append("cümledeki sayı alıntıda yok")
    rows = _rows_with(quote, source)
    if not codes_in(said) <= codes_in(" ".join([quote, section, *rows])):
        found.append("cümledeki kod kaynakta yok")
    if not _measures(said) <= measures_in(evidence).union(*map(_row_measures, rows)):
        found.append("cümledeki birim kaynakta yok")
    if _drops_tolerance(said, evidence):
        found.append("tolerans düşmüş")
    if _breaks_value(said, evidence):
        found.append("değer kaynakta daha uzun bir değerin parçası")
    if _claims_absence(text, quote):
        found.append("belgede olmayan bir şeyi iddia ediyor")
    if _FOREIGN_SCRIPT_RE.search(said) and not _FOREIGN_SCRIPT_RE.search(evidence):
        found.append("başka alfabeden karakter")
    return found + cell_bond_problems(text, quote, source, known, labels)


def is_quoted(quote: str, source: str) -> bool:
    """Kesintisiz ya da tablo satırının ara hücrelerini atlayarak alıntılanmış."""
    if not _plain(quote):
        return False
    return _contains_whole(_plain(source), _plain(quote)) or (
        "|" in quote and any(quotes_row(quote, line) for line in source.splitlines())
    )


def _rows_with(quote: str, source: str) -> list[str]:
    return [line for line in source.splitlines() if quotes_row(quote, line)]


def _own_label_numbers(text: str, quote: str, source: str, known: Names) -> set[str]:
    """Yalnız değeri alıntılanan hücrenin başlığındaki sayı ("38: 72,0" hücresindeki 38), soruda da
    geçiyorsa. Değerin kendisi de söylenmeli ve tek hücrede geçmeli; yoksa başlık onun yerine
    geçerdi."""
    cells = [
        label
        for line in source.splitlines()
        for label, value in labeled_cells(line, last=True)
        if _contains_whole(_plain(value), _plain(quote))
    ]
    said = _contains_whole(text, _plain(quote))
    if len(cells) != 1 or not said:
        return set()
    return value_numbers(cells[0]) & value_numbers(known.asked)


def _asked_names(text: str, title: str, section: str, known: Names) -> set[str]:
    """Değer değil ad olan sayılar: konuşmada geçen ve belge adının başında yazan ürün numarası
    ("6000001 ölçü föyü"), ya da soruda, cümlede ve bölüm adında aynı sözcükle geçen sayı
    ("Tier 3")."""
    named = [
        set(_NAMED_NUMBER_RE.findall(fold_identifier(t))) for t in (text, section, known.asked)
    ]
    numbers = {number for _, number in set.intersection(*named)}
    product = _LEADING_NUMBER_RE.match(title.strip())
    return numbers | ({product[0]} & value_numbers(known.talk) if product else set())


def _word_numbers(text: str) -> set[str]:
    return {_WORD_NUMBERS[word] for word in re.findall(r"\w+", text) if word in _WORD_NUMBERS}


def _measures(text: str) -> set[tuple[str, str]]:
    """Kodun ardındaki harf birim değildir ("K-1126 S")."""
    return {(number, unit) for number, unit in measures_in(text) if number in value_numbers(text)}


def _row_measures(row: str) -> set[tuple[str, str]]:
    """Birimi başlığında yazan değerler: "Bel (cm): 42". İlk hücre rakamsız bir satır adıysa
    birimi bütün satırındır: "Tork (Nm) | A: 12"."""
    first, *others = row.split("|")
    name = first.rpartition(":")[2]
    spread = header_units(name) if others and not value_numbers(name) else set()
    return {
        (number, unit)
        for cell in (first, *others)
        for _, value in labeled_cells(cell)
        for number in value_numbers(value)
        for unit in header_units(cell) | spread
    }


def _drops_tolerance(text: str, quote: str) -> bool:
    """Kaynakta "11 (± 1)" yazan değer toleransıyla söylenir."""
    said, kept = value_numbers(text), plus_minus_numbers(text)
    return any(
        canonical_number(value) in said and canonical_number(tolerance) not in kept
        for value, tolerance in TOLERANCE_RE.findall(quote)
    )


def _breaks_value(text: str, quote: str) -> bool:
    """Kaynakta "12 1/4" yazıyorsa "12" ya da "1/4" söylenemez; bütün olarak da geçiyorsa geçtiği
    kadar söylenebilir. Kaynakta "±" ile yazmayan sayı cümlede "±" alamaz."""
    whole, pieces = whole_values(quote)
    said: Counter[str] = whole_values(text)[0]
    partial = any(value in pieces and count > whole[value] for value, count in said.items())
    return partial or not plus_minus_numbers(text) <= plus_minus_numbers(quote)


def _claims_absence(text: str, quote: str) -> bool:
    """Alıntı bir şeyin var olduğunu gösterir, olmadığını gösteremez; o iddia yalnız "Belgelerde
    bulamadım" diye verilir. İfade kaynağın kendi sözüyse geçer. Kaynağın neyi kapsadığını anlatan,
    denetlenecek değeri olmayan cümle de böyledir ("Kaynaklarda sadece kalça için bilgi var")."""
    said, evidence = turkish_lower(text), turkish_lower(quote)
    has_value = bool(numbers_in(text) or identifiers_in(text))
    patterns = [_ABSENCE_RE] if has_value else [_ABSENCE_RE, _SOURCE_TALK_RE]
    return any(pattern.search(said) and not pattern.search(evidence) for pattern in patterns)


def _contains_whole(text: str, quote: str) -> bool:
    """Alıntı sözcüğün ya da sayının ortasından kesilemez: "15 mm" içinde "5 mm" yoktur."""
    start = r"(?<!\w)(?<!\d[.,])" if quote[0].isalnum() else ""
    end = r"(?!\w)(?![.,]\d)" if quote[-1].isalnum() else ""
    return re.search(start + re.escape(quote) + end, text) is not None


def _plain(text: str) -> str:
    text = canon_chars(text).replace("‹", "<").casefold().replace("|", " | ")
    return " ".join(text.split())
