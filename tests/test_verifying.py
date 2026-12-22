"""Cümle denetimi: yanlış değer gizlenir, doğru cümle gizlenmez. Satırlar uydurmadır."""

import pytest

from bot.cell_bond import names_in, table_labels
from bot.verifying import is_quoted, problems
from bot.web.document import _mark

WAIST = "Ebat: Bel | S: 38,0 | M: 40,0 | L: 42,0"
LENGTH = "Ebat: İç boy | S: 73,5 | M: 75,5 | L: 77,5"
NUMERIC = "Ebat: İç boy | 38: 72,0 | 40: 74,0"
FRACTIONS = "Dim: AB005 | XS: 24 | SM: 24 1/2 | MD: 25 1/8"
THREAD = "Malzeme: İplik | 100: White // Coral: White 100 | 001: Black // Sky: Black 001"
LOGO = "Malzeme: Logo | 100: White // Coral: Coral 690"
TORQUE = "Tork (Nm) | A-100: 12 | A-200: 15"
SIZE_RANGE = "Grup | Spor | Size Range | XS-4XL"
CHART_RANGE = "Tablo | Beden | Chart Size Range | Apparel (XS-5XL)"
TOLERANCE = "Bel ölçüsü 11 (± 1) cm olmalı."


def _problems(text: str, quote: str, *rows: str, asked: str = "", earlier: str = "") -> list[str]:
    """İlk satır alıntının kaynağı; öbürleri modele giden diğer kaynaklar."""
    return problems(
        text,
        quote,
        rows[0],
        "6000001 ölçü föyü",
        "Tier 3 kuralları",
        names_in(rows, asked, earlier),
        table_labels(rows),
    )


@pytest.mark.parametrize(
    ("text", "quote", "rows", "asked"),
    [
        # Eski ve yeni sistemin karşılaştırmasında yenisinin gösterdiği üç yanlış.
        ("M beden bel 42,0.", "L: 42,0", [WAIST], "M beden bel kaç?"),
        ("Bel ölçüsü 11 cm.", "11 (± 1) cm", [TOLERANCE], ""),
        ("Tolerans belgede belirtilmemiş.", "Bel ölçüsü", [TOLERANCE], ""),
        # Beden, renk ya da yıl söylenmemiş, yanlış söylenmiş ya da iki değer yer değiştirmiş.
        ("Bel 40,0.", "M: 40,0", [WAIST], "bel kaç?"),
        ("Bel 40,0.", "M: 40,0", [WAIST], "L beden bel kaç?"),
        ("M beden 38,0.", "S: 38,0 | M: 40,0", [WAIST], ""),
        ("S beden 40,0, M beden 38,0.", "S: 38,0 | M: 40,0", [WAIST], ""),
        ("İç boy 72,0.", "38: 72,0", [NUMERIC], "40 beden iç boy?"),
        ("İpliğin rengi Black 001.", "001: Black // Sky: Black 001", [THREAD], ""),
        ("Logonun kodu Coral 690.", "Coral 690", [LOGO], ""),
        # Başka satırın ya da benzer adlı alanın değeri.
        ("S beden iç boy 38,0.", "S: 38,0", [WAIST, LENGTH], ""),
        ("Size Range XS-5XL.", "Apparel (XS-5XL)", [CHART_RANGE, SIZE_RANGE], ""),
        # Değerin parçası, eksik işaret, başka birim.
        ("MD beden 25.", "MD: 25 1/8", [FRACTIONS], ""),
        ("Pay ±2.", "Pay: -2", ["Ad: Pay | Pay: -2"], ""),
        ("A-200 tork 15 cm.", "Tork (Nm) | A-200: 15", [TORQUE], ""),
        ("İzin beş gündür.", "İzin 3 gündür", ["İzin 3 gündür."], ""),
        # Satırda olmayan kod, sorulmamış ürün numarası, başka alfabe.
        ("AB006 XS beden 24.", "XS: 24", [FRACTIONS], ""),
        ("6000001 modelinde bel 40,0.", "M: 40,0", [WAIST], "M beden bel?"),
        ("M beden bel 40,0 金.", "M: 40,0", [WAIST], ""),
    ],
)
def test_wrong_sentence_is_caught(text: str, quote: str, rows: list[str], asked: str) -> None:
    assert _problems(text, quote, *rows, asked=asked)


@pytest.mark.parametrize(
    ("text", "quote", "rows", "asked"),
    [
        ("M beden bel 40,0.", "M: 40,0", [WAIST, LENGTH], "bel kaç?"),
        ("Bel 40.", "M: 40,0", [WAIST], "M beden bel kaç?"),
        ("S beden 38,0, M beden 40,0.", "S: 38,0 | M: 40,0", [WAIST], ""),
        ("Bel M bedende 40,0.", "Ebat: Bel | M: 40,0", [WAIST], ""),
        ("40 beden iç boy 74,0.", "74,0", [NUMERIC], "40 beden iç boy?"),
        ("Yaka payı 1,0.", "S: 1,0", ["Ebat: Yaka payı | S: 1,0 | M: 1,0"], ""),
        ("SM beden AB005 24 1/2.", "SM: 24 1/2", [FRACTIONS], ""),
        ("001 renginde iplik Black 001.", "001: Black // Sky: Black 001", [THREAD], ""),
        ("White // Coral renginde logo Coral 690.", "Coral 690", [LOGO], ""),
        ("Chart Size Range XS-5XL.", "Apparel (XS-5XL)", [CHART_RANGE, SIZE_RANGE], ""),
        ("Bel ölçüsü 11 (±1) cm.", "11 (± 1) cm", [TOLERANCE], ""),
        ("A-200 tork 15 Nm.", "Tork (Nm) | A-200: 15", [TORQUE], ""),
        ("Sıcaklık 5 dk 90 °C.", "5 min at 90 °C", ["Heat for 5 min at 90 °C."], ""),
        ("Süre üç dakikadır.", "for three minutes", ["Wait for three minutes."], ""),
        ("6000001 modelinde M beden 40,0.", "M: 40,0", [WAIST], "6000001 M beden bel?"),
        ("Tier 3 için puan 92.", "score: 92", ["Audit score: 92"], "tier 3 için puan?"),
        ("Tolerans belirtilmemiştir.", "belirtilmemiştir", ["Tolerans belirtilmemiştir."], ""),
        ("Aksi belirtilmedikçe pay 1 cm.", "pay 1 cm", ["Dikişte pay 1 cm olur."], ""),
    ],
)
def test_right_sentence_is_kept(text: str, quote: str, rows: list[str], asked: str) -> None:
    assert _problems(text, quote, *rows, asked=asked) == []


def test_the_product_number_may_come_from_the_question_before() -> None:
    said = ("6000001 modelinde M beden 40,0.", "M: 40,0", WAIST)
    assert _problems(*said, asked="peki M?", earlier="6000001 S beden bel?") == []


@pytest.mark.parametrize(
    ("quote", "quoted"),
    [
        ("Ebat: Bel | L: 42,0", True),
        ("L: 42,0 | Ebat: Bel", False),
        ("Ebat: Bel | 42,0", False),
        ("Ebat: Bel | L: 77,5", False),
    ],
)
def test_a_quote_may_skip_whole_cells_of_one_row(quote: str, quoted: bool) -> None:
    assert is_quoted(quote, f"{WAIST}\n{LENGTH}") is quoted


def test_a_quote_that_skips_cells_is_marked_only_in_its_own_row() -> None:
    def marked(text: str) -> list[str]:
        return [piece.text for piece in _mark(text, ["Ebat: Bel | L: 42,0"]) if piece.marked]

    assert marked(WAIST) == ["Ebat: Bel", "L: 42,0"]
    assert marked("Ebat: Kol | S: 40,0 | L: 42,0") == []
