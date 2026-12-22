"""Cevabı beklenen değerle karşılaştırır ve sonuçları sayar."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from bot.answering import Answer, AnswerKind
from bot.text import canon_chars, numbers_in, turkish_lower

_FRACTIONS = str.maketrans({"¼": " 1/4", "½": " 1/2", "¾": " 3/4"})
_UNIT_RE = re.compile(r"(?<=\d)(?=(?:mm|cm|m|kg|gr|g)\b)")


NOT_IN_DOCUMENTS = "YOK"
"""Beklenen sütununda: cevap belgelerde yok, doğrusu "bulamadım" demek."""


class Outcome(StrEnum):
    CORRECT = "doğru"
    WRONG = "uyarısız yanlış"
    WARNED_WRONG = "uyarılı yanlış"
    """Yanlış ama ekranda kaynağı kontrol etmesi söylenir."""
    NOT_FOUND = "bulamadım"
    UNCONFIRMED = "doğrulayamadım"
    ASKED = "soru sordu"
    UNCLEAR = "soruyu anlamadı"
    FAILED = "hata"
    NO_EXPECTED = "beklenen yok"


class Cause(StrEnum):
    """Bulunamayan cevap yolun neresinde kayboldu; düzeltme buna göre seçilir."""

    NOT_READ = "sayfadan metin okunamadı"
    NOT_FETCHED = "arama sayfayı getirmedi"
    VALUE_NOT_READ = "sayfa geldi, beklenen değer metninde yok"
    NOT_SEEN = "değer modele gitti, model göremedi"


@dataclass(frozen=True)
class Question:
    number: str
    text: str
    expected: str
    """"18 1/2 | 18,5": biri yeter. "1 & 2": ikisi de geçmeli.
    `NOT_IN_DOCUMENTS`: cevap verilmemeli. Boşsa cevap puanlanmaz."""
    document: str
    """Doğru belgenin adından bir parça; birden çoksa "|" ile ayrılır."""
    pages: frozenset[int]

    @property
    def answerable(self) -> bool:
        return self.expected != NOT_IN_DOCUMENTS


@dataclass(frozen=True)
class Result:
    question: Question
    outcome: Outcome
    answer: str
    places: tuple[str, ...]
    right_source: bool | None
    """Kaynaklardan biri beklenen belge ve sayfa mı; belgesi yazılmamışsa None."""
    other_numbers: tuple[str, ...]
    """Cevapta olup soruda ve beklenen değerde olmayan sayılar; elle bakılacak yeri gösterir."""
    vetoed: bool | None
    """Hakem cevabı gizlerdi. Hakeme sorulmadıysa None."""
    veto_reason: str
    seconds: float
    hidden: tuple[str, ...] = ()
    """Denetimin göstermediği cümleler."""
    cause: Cause | None = None
    judge_seconds: float | None = None
    """Hakemin cevaba eklediği bekleme."""

    @property
    def hid_correct(self) -> bool:
        """Beklenen değer gösterilmedi ama gizlenen cümlelerde vardı."""
        return (
            self.question.answerable
            and self.outcome is not Outcome.CORRECT
            and _states(" ".join(self.hidden), self.question.expected)
        )


@dataclass(frozen=True)
class Judged:
    asked: int
    wrong_stopped: int
    correct_hidden: int

    @property
    def stays(self) -> bool:
        """Kalma kuralı: en az 2 yanlışı durdurur, bunlar da gizlediği doğrulardan fazladır."""
        return self.wrong_stopped >= 2 and self.wrong_stopped > self.correct_hidden


def outcome_of(question: Question, reply: Answer) -> Outcome:
    if not question.expected:
        return Outcome.NO_EXPECTED
    if reply.kind is AnswerKind.CLARIFY:
        return Outcome.ASKED
    if reply.kind is AnswerKind.UNCLEAR:
        return Outcome.UNCLEAR
    if reply.kind is AnswerKind.UNCONFIRMED:
        return Outcome.UNCONFIRMED
    if reply.kind in (AnswerKind.NOT_FOUND, AnswerKind.UNREADABLE):
        return Outcome.NOT_FOUND if question.answerable else Outcome.CORRECT
    if question.answerable and _states(reply.text, question.expected):
        return Outcome.CORRECT
    return Outcome.WARNED_WRONG if _warned(reply) else Outcome.WRONG


def cause_of(question: Question, reply: Answer, page_read: bool) -> Cause | None:
    """Yalnız "bulamadım" cevabına bakılır. `page_read`: yüklemede sayfadan metin çıkmış."""
    if outcome_of(question, reply) is not Outcome.NOT_FOUND or not question.document:
        return None
    if not page_read:
        return Cause.NOT_READ
    fetched = [
        source
        for source in reply.searched
        if is_expected_place(question, source.title, source.page)
    ]
    if not fetched:
        return Cause.NOT_FETCHED
    text = " ".join(source.text for source in fetched)
    return Cause.NOT_SEEN if _states(text, question.expected) else Cause.VALUE_NOT_READ


def _warned(reply: Answer) -> bool:
    """İlk cümle cevabın kendisidir; uyarı yalnız sonraki bir cümledeyse yanlış uyarısız sayılır."""
    return bool(reply.absent_codes) or any(s.unconfirmed for s in reply.sentences[:1])


def right_source(question: Question, reply: Answer) -> bool | None:
    if not question.document or not reply.sentences:
        return None
    return any(
        is_expected_place(question, sentence.source.title, sentence.source.page)
        for sentence in reply.sentences
    )


def is_expected_place(question: Question, title: str, page: int | None) -> bool:
    names = [_plain(name) for name in question.document.split("|")]
    return any(name in _plain(title) for name in names) and (
        not question.pages or page in question.pages
    )


def other_numbers(question: Question, reply: Answer) -> tuple[str, ...]:
    if reply.kind is not AnswerKind.ANSWER:
        return ()
    known = numbers_in(question.text) | numbers_in(question.expected)
    return tuple(sorted(numbers_in(reply.text) - known))


def judged(results: Sequence[Result]) -> Judged:
    """Hakemin iki etkisi ayrı sayılır; beklenen değeri olmayan soru katılmaz."""
    seen = [r for r in results if r.vetoed is not None and r.outcome is not Outcome.NO_EXPECTED]
    vetoed = [r.outcome for r in seen if r.vetoed]
    wrong = vetoed.count(Outcome.WRONG) + vetoed.count(Outcome.WARNED_WRONG)
    return Judged(len(seen), wrong, vetoed.count(Outcome.CORRECT))


def _states(text: str, expected: str) -> bool:
    plain = _plain(text)
    return any(
        all(_contains_whole(plain, _plain(part)) for part in choice.split("&"))
        for choice in expected.split("|")
        if choice.strip()
    )


def _contains_whole(text: str, value: str) -> bool:
    """ "7", "17" ya da "7 1/2" içinde; "3/4", "1 3/4" içinde bulunmuş sayılmaz."""
    start, end = r"(?<!\w)(?<!\d[.,/])", r"(?!\w)(?![.,/]\d)"
    if value[-1:].isdigit() and "/" not in value:
        end += r"(?!\s\d+/\d)"
    if re.match(r"\d+/", value):
        start += r"(?<!\d\s)"
    return re.search(start + re.escape(value) + end, text) is not None


def _plain(text: str) -> str:
    text = canon_chars(text.translate(_FRACTIONS)).replace("–", "-")
    return _UNIT_RE.sub(" ", " ".join(turkish_lower(text, merge_dotless_i=True).split()))
