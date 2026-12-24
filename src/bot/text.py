"""Metindeki teknik adları ve değerleri bulur."""

import re
import unicodedata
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


_LETTER_PREFIXED_CODE_RE = re.compile(r"\b[A-Za-z]{1,5}-?\d+[A-Za-z]*\b")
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
