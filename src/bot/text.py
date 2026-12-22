"""Metindeki teknik adları ve değerleri bulur."""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from typing import Literal

UPPER = "A-ZÇĞİÖŞÜ"
_LOWER = "a-zçğıöşü"
_IDENTIFIER_RE = re.compile(
    r"(?<![\w-])(?:"
    rf"[{UPPER}][{UPPER}0-9]*(?:[_-][{UPPER}0-9]+)+"
    rf"|[{_LOWER}][{_LOWER}0-9]*(?:_[{_LOWER}0-9]+)+"
    rf"|[{UPPER}]+\d+[{UPPER}]*"
    r")(?![\w-])"
)
_BACKTICK_RE = re.compile(r"`([^`\n]+)`")
_TURKISH_UPPER_I = str.maketrans({"I": "ı", "İ": "i"})


def _build_char_table() -> dict[int, str]:
    # U+2010 kısa tiredir: kod ve eksi işareti tanınır. U+2011'i (Word'ün bölünmez tiresi) NFKC
    # U+2010'a indirir.
    table = {ord("×"): "x", ord("✕"): "x", ord("⁄"): "/", ord("⓿"): "0", 0x2010: "-"}
    for start, first in ((0x2776, 1), (0x2780, 1), (0x278A, 1), (0x24F5, 1), (0x24EB, 11)):
        for offset in range(10):
            table[start + offset] = str(first + offset)
    return table


_CHAR_TABLE = _build_char_table()


def canon_chars(text: str) -> str:
    """Kaynak, alıntı ve cevabı aynı karakter biçimine getirir."""
    return unicodedata.normalize("NFKC", text.translate(_CHAR_TABLE)).translate(_CHAR_TABLE)


def turkish_lower(text: str, *, merge_dotless_i: bool = False) -> str:
    """Türkçe küçük harf (I → ı, İ → i). merge_dotless_i: ı ile i ayrılmaz ("KILIF", "kilif",
    "kılıf" aynı); büyük harfle ya da Türkçe klavyesiz yazılmış ad ve kodları eşleştirmek için."""
    lowered = text.translate(_TURKISH_UPPER_I).casefold()
    return lowered.replace("ı", "i") if merge_dotless_i else lowered


def fold_identifier(value: str) -> str:
    return turkish_lower(value, merge_dotless_i=True)


def contains_token(text: str, token: str) -> bool:
    """Değer yalnız tam değer olarak geçiyorsa eşleşir ("4", "74,5" içinde sayılmaz)."""
    return re.search(rf"(?<![\w.,-]){re.escape(token)}(?![\w,-]|\.\d)", text) is not None


def identifiers_in(text: str) -> set[str]:
    """Kod, tablo, kolon ve komut adları gibi birebir olması gereken teknik adlar."""
    canon = canon_chars(text)
    quoted = {fold_identifier(match) for match in _BACKTICK_RE.findall(canon)}
    remainder = _BACKTICK_RE.sub(" ", canon)
    return quoted | {fold_identifier(m.group(0)) for m in _IDENTIFIER_RE.finditer(remainder)}


_TURKISH_WORD_RE = re.compile(r"\w*[ğışĞİŞ]\w*|\b(?:ve|bir|bu|ile|veya|için|olarak)\b")
_ENGLISH_WORD_RE = re.compile(r"\b(?:the|and|of|to|for|is|in|with|or)\b")


def guess_language(texts: Iterable[str]) -> Literal["turkish", "english"]:
    """Kelime aramasının ekleri hangi dile göre atacağı. Eşitlikte İngilizce."""
    turkish = english = 0
    for text in texts:
        turkish += len(_TURKISH_WORD_RE.findall(text))
        english += len(_ENGLISH_WORD_RE.findall(text.lower()))
    return "turkish" if turkish > english else "english"


def is_english(text: str) -> bool:
    """Yalnız açıkça İngilizce olan metin; kısa ve belirsiz metin Türkçe sayılır."""
    return bool(_ENGLISH_WORD_RE.search(text)) and not _TURKISH_WORD_RE.search(text)


NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")


def numbers_in(text: str) -> set[str]:
    return {number.replace(",", ".") for number in NUMBER_RE.findall(canon_chars(text))}


# Bir sayı bütün ayraçlarıyla tek değerdir: "1,234.50" ve "12.05.2024" bölünmez. Sahiplenici
# (possessive) eşleşme geri çekilmez; sayının yalnız başı ayrı bir değer olarak yakalanamaz.
NUMBER = r"\d++(?:[.,]\d++)*+"
MINUS_SIGNS = "-−–"
_SIGNED_NUMBER_RE = re.compile(rf"(?:(?<![\w.,])[{MINUS_SIGNS}](?=\d))?{NUMBER}")
_AMBIGUOUS_GROUPING_RE = re.compile(r"[1-9]\d{0,2}[.,]\d{3}")
TOLERANCE_RE = re.compile(rf"({NUMBER})\s*\(\s*±\s*({NUMBER})\s*\)")
_LETTER_PREFIXED_CODE_RE = re.compile(r"\b[A-Za-z]{1,5}-?\d+[A-Za-z]*\b")
_LEADING_DECIMAL_RE = re.compile(r"(?<![\d.,])(?:\.|,(?=\d{1,3}(?!\d)))(\d)")  # ",2025" yıl
_SAME_UNITS = {
    "inch": "inch", "inches": "inch", "in": "inch", "inç": "inch", "″": "inch", '"': "inch",
    "dakika": "min", "dk": "min", "min": "min", "saniye": "s", "sn": "s", "sec": "s", "s": "s",
    "saat": "h", "h": "h", "l": "l", "lt": "l", "g": "g", "gr": "g",
}  # fmt: skip
UNIT_PATTERN = (
    "inches|dakika|saniye|inch|khz|rpm|bar|psi|kpa|mpa|min|sec|saat|gün|inç|mm|cm|km|in|ft|µm|gr|kg"
    '|mg|lb|oz|nm|kv|ma|kw|hz|dk|sn|°c|°f|pa|lt|ml|cc|tl|m|g|n|v|a|w|s|h|l|″|"|°|%'
)
_MEASURE_RE = re.compile(rf"(?<![\w.,])({NUMBER})\s?({UNIT_PATTERN})(?!\w)", re.IGNORECASE)
_HEADER_UNIT_RE = re.compile(rf"[(\[]\s*({UNIT_PATTERN})\s*[)\]]", re.IGNORECASE)


def normalized(text: str) -> str:
    """Boşluk, tırnak, tire ve büyük-küçük harf farklarını yok sayar."""
    folded = canon_chars(text).casefold().replace("\xa0", " ")
    for original, replacement in (("’", "'"), ("“", '"'), ("”", '"'), ("–", "-"), ("—", "-")):
        folded = folded.replace(original, replacement)
    return re.sub(r"\s+", " ", re.sub(r"\s*-\s*", "-", folded)).strip()


def canonical_number(raw: str) -> str:
    """Aynı sayının yazım farkı yok sayılır; binlik mi ondalık mı belirsizse yazıldığı gibi kalır.

    "40,0" ile "40" aynıdır. "1.000" ve "1.500" binlik de olabilir, bu yüzden "1" ya da "1,5"
    ile eşleşmez. Birden çok ayraçlı sayı ("1.234,50", "12.05.2024") da yazıldığı gibi kalır.
    Eksi işareti değerin parçasıdır.
    """
    sign = "-" if raw[:1] in MINUS_SIGNS else ""
    digits = raw.lstrip(MINUS_SIGNS)
    if _AMBIGUOUS_GROUPING_RE.fullmatch(digits) or len(re.findall("[.,]", digits)) > 1:
        return sign + digits
    value = digits.replace(",", ".")
    return sign + (value.rstrip("0").rstrip(".") if "." in value else value)


def value_numbers(text: str) -> set[str]:
    """Değer sayıları: kod içindeki rakamlar hariç. "40,0" ile "40" aynıdır, eksi sayılır."""
    return {
        canonical_number(match.group(0)) for match in _SIGNED_NUMBER_RE.finditer(_value_text(text))
    }


def _value_text(text: str) -> str:
    cleaned = canon_chars(text)
    cleaned = _LEADING_DECIMAL_RE.sub(r"0.\1", cleaned)
    return _LETTER_PREFIXED_CODE_RE.sub(" ", cleaned)


# Kesir ("1/4") ve boşlukla yazılmış karma kesir ("12 1/4") tek değerdir. Tarih ("12/08"), beş
# ve daha çok haneli kod ("1361426 1/2 Zip") ve bileşik kesir ("3/2") kesir sayılmaz.
_WHOLE_VALUE_RE = re.compile(
    rf"(?<![\w.,/])(?:(\d{{1,4}}) )?([1-9]\d*)/([1-9]\d*)(?![\w/]|[.,]\d)|{NUMBER}"
)
_PLUS_MINUS_RE = re.compile(rf"±\s*({NUMBER})")


def whole_values(text: str) -> tuple[Counter[str], set[str]]:
    """(bütün değerlerin sayımı, kesirlerin parçaları). İşaret sayılmaz: "-1 1/4" ile "1 1/4"
    aynı bütündür. "25 1/8" içindeki "25" ve "1/8" bütün değer değil, parçadır."""
    whole: Counter[str] = Counter()
    pieces: set[str] = set()
    for match in _WHOLE_VALUE_RE.finditer(_value_text(text)):
        head, top, bottom = match.groups()
        if top is None or int(top) >= int(bottom):
            whole.update(canonical_number(n) for n in re.findall(NUMBER, match.group(0)))
            continue
        whole[match.group(0)] += 1
        pieces |= {top, bottom} | ({head, f"{top}/{bottom}"} if head else set())
    return whole, pieces


def plus_minus_numbers(text: str) -> set[str]:
    return {canonical_number(n) for n in _PLUS_MINUS_RE.findall(canon_chars(text))}


def _unit(name: str) -> str:
    return _SAME_UNITS.get(name.casefold(), name.casefold())


def measures_in(text: str) -> set[tuple[str, str]]:
    """Birimiyle yazılmış değerler: ("5", "mm"). "dk" ile "min" gibi eş birimler aynı yazılır."""
    found = _MEASURE_RE.findall(canon_chars(text))
    return {(canonical_number(number), _unit(unit)) for number, unit in found}


def header_units(label: str) -> set[str]:
    """Başlıkta parantez içinde yazan birimler: "Boy [mm]". Parantezsiz "Beden M" birim değildir."""
    return {_unit(unit) for unit in _HEADER_UNIT_RE.findall(canon_chars(label))}


def codes_in(text: str) -> set[str]:
    """Harfle başlayıp rakam içeren kodlar; tire ve boşluk farkı yok."""
    codes = _LETTER_PREFIXED_CODE_RE.findall(canon_chars(text))
    return {fold_identifier(code).replace("-", "") for code in codes}


_PRODUCT_CODE_RE = re.compile(
    rf"{_IDENTIFIER_RE.pattern}|{_LETTER_PREFIXED_CODE_RE.pattern}|(?<![\d.,])\d{{5,}}(?!\d|[.,]\d)"
)


def product_codes(text: str) -> dict[str, str]:
    """Ürün, sürüm ve hata kodları: karşılaştırma biçimi ve yazılışı. Rakamsız kısaltma kod
    sayılmaz ("T-SHIRT"); yalnız rakamsa en az beş hanelidir."""
    found = (match[0] for match in _PRODUCT_CODE_RE.finditer(canon_chars(text)))
    return {
        re.sub(r"[-_]", "", fold_identifier(code)): code
        for code in found
        if any(character.isdigit() for character in code)
    }
