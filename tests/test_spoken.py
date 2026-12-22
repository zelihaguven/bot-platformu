"""Okuma metni: değer kaybolmadan, kulakla anlaşılır biçime dönüşür."""

import pytest

from bot.answering import Answer, AnswerKind, Sentence, Source
from bot.spoken import QUESTION_ON_SCREEN, VALUE_ON_SCREEN, speech, spoken_text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Bel 42,5 cm.", "Bel kırk iki virgül beş santimetre."),
        ("Dış paça 103,0'dır.", "Dış paça yüz üç virgül sıfırdır."),
        ("Ölçü 42,5 cm'dir.", "Ölçü kırk iki virgül beş santimetredir."),
        ("Tolerans 0,05 mm.", "Tolerans sıfır virgül sıfır beş milimetre."),
        ("Fiyat 1200 TL.", "Fiyat bin iki yüz lira."),
        ("Fiyat 1500 TL'dir.", "Fiyat bin beş yüz liradır."),  # ek okunuşa uyar
        ("Fark 5 TL'de kalır.", "Fark beş lirada kalır."),
        ("Fiyat 5 TL'ye çıktı.", "Fiyat beş liraya çıktı."),
        ("Tutar 5 TL'yi aşmaz.", "Tutar beş lirayı aşmaz."),
        ("Bir 5 TL'lik parça.", "Bir beş liralık parça."),
        ("Fark 5 TL'den az.", "Fark beş liradan az."),
        ("Tutar 5 TL'deki gibi.", "Tutar beş liradaki gibi."),
        ("Ağırlık 2 kg'dir.", "Ağırlık iki kilogramdır."),
        ("Ölçü 5 mm'dir.", "Ölçü beş milimetredir."),
        ("Fark 2 kg'den az.", "Fark iki kilogramdan az."),
        ("Yükü 5 kg'daki gibi.", "Yükü beş kilogramdaki gibi."),  # -ki uyuma girmez
        ("Ağırlık 5 kg'ken.", "Ağırlık beş kilogramken."),
        ("Oran %5.", "Oran yüzde beş."),
        ("Ölçü 11 (± 1) cm.", "Ölçü on bir (artı eksi bir) santimetre."),
        ("Süre 75 saniyedir.", "Süre yetmiş beş saniyedir."),
        ("Yıl 2026.", "Yıl iki bin yirmi altı."),
        ("Adet 21000.", "Adet yirmi bir bin."),
    ],
)
def test_numbers_and_units_are_read_in_turkish(text: str, expected: str) -> None:
    assert spoken_text(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("PNT-1162 modeli", "pe ne te bir bir altı iki modeli"),
        ("Etiket ETK-3353'tür.", "Etiket e te ke üç üç beş üçtür."),
        ("Hata E050 oldu.", "Hata e sıfır beş sıfır oldu."),
        ("L beden", "le beden"),
        ("XL beden", "iks le beden"),
    ],
)
def test_codes_are_spelled_so_each_character_is_heard(text: str, expected: str) -> None:
    assert spoken_text(text) == expected


def test_technical_names_are_read_as_words() -> None:
    assert spoken_text("DEPO_SAYIM tablosu") == "depo sayım tablosu"


def test_ordinary_words_are_left_alone() -> None:
    text = "Bu bilgi kaynakta yazıyor."

    assert spoken_text(text) == text


def test_other_languages_are_not_rewritten() -> None:
    text = "Waist is 42.5 cm for PNT-1162."

    assert spoken_text(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Binlik mi ondalık mı belirsiz: ayraçtan sonrası rakam rakam, değer yorumlanmaz.
        ("Parti 1.500 adet.", "Parti bir nokta beş sıfır sıfır adet."),
        ("Parti 1,500 adet.", "Parti bir virgül beş sıfır sıfır adet."),
        # Türkçe biçim (binlik nokta, ondalık virgül) belirsiz değil.
        ("Fiyat 1.234,50 TL.", "Fiyat bin iki yüz otuz dört virgül beş sıfır lira."),
        ("Toplam 1.234.567 adet.", "Toplam bir iki üç dört beş altı yedi adet."),
        # Tek ayraçlı nokta saat ya da tarih olabilir; yorumlanmaz.
        ("Saat 14.30.", "Saat on dört nokta üç sıfır."),
        ("Teslim 15.06.", "Teslim on beş nokta sıfır altı."),
        # Başka karışık biçimler yazıldığı gibi okunur.
        ("Değer 1,234.50.", "Değer bir virgül iki üç dört nokta beş sıfır."),
        ("Tarih 12.05.2024.", "Tarih on iki nokta sıfır beş nokta iki sıfır iki dört."),
        ("Oran 12%.", "Oran yüzde on iki."),
        # Sayı ya bütün okunur ya hiç dokunulmaz; parçası okunmaz.
        (
            "Aralık 1.500-2.000 mm.",
            "Aralık bir nokta beş sıfır sıfır tire iki nokta sıfır sıfır sıfır milimetre.",
        ),
        ("Aralık 5-10 mm.", "Aralık beş tire on milimetre."),
        ("Sıcaklık -1.500 derece.", "Sıcaklık eksi bir nokta beş sıfır sıfır derece."),
        # Harfe ya da çarpıya bitişik sayı TTS'e gitmez; değer ekranda kalır.
        ("Kod x1.500 ve 2,5x3,5.", VALUE_ON_SCREEN),
        ("Oran %1.500.", "Oran yüzde bir nokta beş sıfır sıfır."),
    ],
)
def test_grouped_numbers_never_change_value(text: str, expected: str) -> None:
    assert spoken_text(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ağırlık 500 gr.", "Ağırlık beş yüz gram."),
        # "g" ivme de olabilir ("50 g"): yazıldığı gibi kalır.
        ("Titreşim 50 g.", "Titreşim elli g."),
        ("Hacim 2 lt.", "Hacim iki litre."),
        ("Fiyat 5 tl.", "Fiyat beş lira."),
        ("Fiyat 5 Tl.", "Fiyat beş lira."),
        # Tek harfli birim büyük harfle yazılırsa beden olabilir; birim sayılmaz.
        ("Beden 38 M.", "Beden otuz sekiz me."),
        ("Beden 42 L.", "Beden kırk iki le."),
    ],
)
def test_units_come_from_the_shared_unit_list(text: str, expected: str) -> None:
    assert spoken_text(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Paket x1.500 adettir.",
        "Etiket ölçüsü 2,5x3,5 cm.",
        "M8x1,25 vida kullanılır.",
        "Çözünürlük 1024x768.",
        "Ölçü 27½ inç.",
        "Kumaş 190gm/m2 ağırlığında.",
        "Eksi tolerans -3/8.",
        "Kullanım 7ABC örneğinde.",
        "Değer %5-10 arası.",
        "Ölçü 27 ½ inç.",
        "Ölçü ½ inç.",
    ],
)
def test_number_glued_to_letters_or_fractions_is_left_on_screen(text: str) -> None:
    """TTS bitişik yazımı kendi yorumlar ve sayının bir parçasını okuyabilir (kural 1)."""
    assert spoken_text(text) == VALUE_ON_SCREEN


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tolerans ±0,5 cm.", "Tolerans artı eksi sıfır virgül beş santimetre."),
        ("Sıcaklık −5 °C.", "Sıcaklık eksi beş santigrat derece."),
        ("1-5 yıl kıdemde izin 15 gündür.", "bir tire beş yıl kıdemde izin on beş gündür."),
        ("Fire oranı 5%.", "Fire oranı yüzde beş."),
        ("Hata E050 oldu.", "Hata e sıfır beş sıfır oldu."),
        ("Renk Black 001.", "Renk Black sıfır sıfır bir."),
    ],
)
def test_forms_the_voice_reads_whole_are_still_read(text: str, expected: str) -> None:
    assert spoken_text(text) == expected


def test_understood_question_is_read_before_the_checked_sentences() -> None:
    source = Source("Föy", 1, "", None, "Bel 42 cm.", 1, 1, False)
    reply = Answer(
        AnswerKind.ANSWER,
        "Bel 42 cm.",
        (Sentence("Bel 42 cm.", source, "Bel 42 cm"),),
        "M beden beli kaç?",
    )

    assert speech(reply) == ["Şunu anladım: me beden beli kaç?", "Bel kırk iki santimetre."]


def test_general_answer_says_it_has_no_source() -> None:
    assert speech(Answer(AnswerKind.GENERAL, "Merhaba."))[-1].startswith("Bu genel bilgi")


@pytest.mark.parametrize(
    ("text", "quote", "read"),
    [
        ("Bel 42 cm.", "Bel 42 cm", VALUE_ON_SCREEN),
        ("Bel kırk iki santimetre.", "Bel 42 cm", VALUE_ON_SCREEN),
        ("Bel lastiklidir.", "Bel lastikli", "Bel lastiklidir."),
    ],
)
def test_value_seen_only_in_a_picture_is_not_read(text: str, quote: str, read: str) -> None:
    source = Source("Taranmış föy", 1, "", None, quote, 1, 1, True)
    reply = Answer(AnswerKind.ANSWER, text, (Sentence(text, source, quote),))
    assert speech(reply) == [read]


def test_question_with_an_unchecked_value_stays_on_screen() -> None:
    assert speech(Answer(AnswerKind.CLARIFY, "Hangi bölüm?")) == ["Hangi bölüm?"]
    assert speech(Answer(AnswerKind.CLARIFY, "42 mi 44 mü?")) == [QUESTION_ON_SCREEN]
