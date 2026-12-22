"""Cevabı beklenen değerle karşılaştırır ve sonuçları sayar."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from bot.answering import Answer, AnswerKind
from bot.text import canon_chars, numbers_in, turkish_lower

_FRACTIONS = str.maketrans({"¼": " 1/4", "½": " 1/2", "¾": " 3/4"})
_UNIT_RE = re.compile(r"(?<=\d)(?=(?:mm|cm|m|kg|gr|g)\b)")


class Outcome(StrEnum):
    CORRECT = "doğru"
    WRONG = "yanlış"
    NOT_FOUND = "bulamadım"
    UNCONFIRMED = "doğrulayamadım"
    ASKED = "soru sordu"
    FAILED = "hata"
    NO_EXPECTED = "beklenen yok"


@dataclass(frozen=True)
class Question:
    number: str
    text: str
    expected: str
    """"18 1/2 | 18,5": biri yeter. "1 & 2": ikisi de geçmeli. Boşsa cevap puanlanmaz."""
    document: str
    """Doğru belgenin adından bir parça; birden çoksa "|" ile ayrılır."""
    pages: frozenset[int]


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

    @property
    def hid_correct(self) -> bool:
        """Beklenen değer gösterilmedi ama gizlenen cümlelerde vardı."""
        return self.outcome is not Outcome.CORRECT and _states(
            " ".join(self.hidden), self.question.expected
        )


@dataclass(frozen=True)
class Judged:
    asked: int
    wrong_stopped: int
    correct_hidden: int


def outcome_of(question: Question, reply: Answer) -> Outcome:
    if not question.expected:
        return Outcome.NO_EXPECTED
    if reply.kind is AnswerKind.CLARIFY:
        return Outcome.ASKED
    if reply.kind is AnswerKind.UNCONFIRMED:
        return Outcome.UNCONFIRMED
    if reply.kind in (AnswerKind.NOT_FOUND, AnswerKind.UNREADABLE):
        return Outcome.NOT_FOUND
    return Outcome.CORRECT if _states(reply.text, question.expected) else Outcome.WRONG


def right_source(question: Question, reply: Answer) -> bool | None:
    if not question.document or not reply.sentences:
        return None
    names = [_plain(name) for name in question.document.split("|")]
    return any(
        any(name in _plain(sentence.source.title) for name in names)
        and (not question.pages or sentence.source.page in question.pages)
        for sentence in reply.sentences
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
    return Judged(len(seen), vetoed.count(Outcome.WRONG), vetoed.count(Outcome.CORRECT))


def _states(text: str, expected: str) -> bool:
    plain = _plain(text)
    return any(
        all(_contains_whole(plain, _plain(part)) for part in choice.split("&"))
        for choice in expected.split("|")
        if choice.strip()
    )


def _contains_whole(text: str, value: str) -> bool:
    """ "7" değeri "17", "2,7" ya da "7 1/2" içinde bulunmuş sayılmaz."""
    start, end = r"(?<!\w)(?<!\d[.,/])", r"(?!\w)(?![.,/]\d)"
    if value[-1:].isdigit() and "/" not in value:
        end += r"(?!\s\d+/\d)"
    return re.search(start + re.escape(value) + end, text) is not None


def _plain(text: str) -> str:
    text = canon_chars(text.translate(_FRACTIONS)).replace("–", "-")
    return _UNIT_RE.sub(" ", " ".join(turkish_lower(text, merge_dotless_i=True).split()))
