"""Puanlama ve ölçüm; model yerine hazır cevaplar kullanılır."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import psycopg
import pytest
from openpyxl import Workbook, load_workbook

from bot.answering import Answer, AnswerKind, Sentence, Source, answer
from bot.demo import load
from bot.measuring import measure, read_questions, summary, write_results
from bot.model import Model, ModelUnavailable
from bot.scoring import (
    NOT_IN_DOCUMENTS,
    Cause,
    Judged,
    Outcome,
    Question,
    cause_of,
    outcome_of,
    right_source,
)
from bot.stand_in import StandInModel

QUESTION = Question("1", "Bel kaç?", "42", "Föy", frozenset({3}))


def _answer(text: str, title: str = "Föy A", page: int = 3) -> Answer:
    source = Source(title, page, "", None, text, 1, 1, False)
    return Answer(AnswerKind.ANSWER, text, (Sentence(text, source, text),))


@pytest.mark.parametrize(
    ("text", "expected", "outcome"),
    [
        ("Inseam 7 inç.", "7", "doğru"),
        ("Inseam 17 inç.", "7", "uyarısız yanlış"),
        ("Inseam 2,7 inç.", "7", "uyarısız yanlış"),
        ("Inseam 7 1/2 inç.", "7", "uyarısız yanlış"),
        ("Kıvırma 3/4 inç.", "3/4", "doğru"),
        ("Kıvırma 1 3/4 inç.", "3/4", "uyarısız yanlış"),
        ("Kıvırma 1¾ inç.", "3/4", "uyarısız yanlış"),
        ("Bel 18½ inç.", "18 1/2", "doğru"),
        ("Bel 18,5 inç.", "18 1/2 | 18,5", "doğru"),
        ("Pay 1mm–2mm olmalı.", "1 & 2", "doğru"),
        ("Pay 1 mm olmalı.", "1 & 2", "uyarısız yanlış"),
        ("Oran %95.", "95", "doğru"),
        ("Rengi SİYAH.", "black | siyah", "doğru"),
        ("Miktar 140.0000.", "140", "uyarısız yanlış"),
    ],
)
def test_expected_value_must_stand_whole_in_the_answer(
    text: str, expected: str, outcome: str
) -> None:
    assert outcome_of(replace(QUESTION, expected=expected), _answer(text)) == outcome


def test_silence_and_questions_are_not_wrong_answers() -> None:
    assert outcome_of(QUESTION, Answer(AnswerKind.NOT_FOUND, "")) is Outcome.NOT_FOUND
    assert outcome_of(QUESTION, Answer(AnswerKind.UNCONFIRMED, "")) is Outcome.UNCONFIRMED
    assert outcome_of(QUESTION, Answer(AnswerKind.CLARIFY, "42 mi?")) is Outcome.ASKED
    assert outcome_of(replace(QUESTION, expected=""), _answer("42")) is Outcome.NO_EXPECTED


@pytest.mark.parametrize(
    ("page_read", "searched", "cause"),
    [
        (False, [], Cause.NOT_READ),
        (True, [("Bel 42", 4)], Cause.NOT_FETCHED),
        (True, [("Bel 4Z", 3)], Cause.VALUE_NOT_READ),
        (True, [("Kol 7", 4), ("Bel 42", 3)], Cause.NOT_SEEN),
    ],
)
def test_a_missing_answer_tells_where_it_was_lost(
    page_read: bool, searched: list[tuple[str, int]], cause: Cause
) -> None:
    sources = tuple(_answer(text, page=page).sentences[0].source for text, page in searched)
    reply = Answer(AnswerKind.NOT_FOUND, "", searched=sources)

    assert cause_of(QUESTION, reply, page_read) is cause
    assert cause_of(QUESTION, replace(_answer("42"), searched=sources), page_read) is None


def test_a_wrong_answer_with_a_warning_is_counted_apart() -> None:
    sure = _answer("Bel 43 cm.")
    read_from_picture = replace(
        sure.sentences[0], source=replace(sure.sentences[0].source, numbers_unconfirmed=True)
    )
    first = replace(sure, sentences=(read_from_picture, sure.sentences[0]))
    later = replace(sure, sentences=(sure.sentences[0], read_from_picture))

    assert outcome_of(QUESTION, first) is Outcome.WARNED_WRONG
    assert outcome_of(QUESTION, later) is Outcome.WRONG
    assert outcome_of(QUESTION, replace(sure, absent_codes=("KX-9",))) is Outcome.WARNED_WRONG
    assert outcome_of(replace(QUESTION, expected="43"), first) is Outcome.CORRECT


def test_only_silence_is_right_when_the_documents_have_no_answer() -> None:
    absent = replace(QUESTION, expected=NOT_IN_DOCUMENTS)
    assert outcome_of(absent, Answer(AnswerKind.NOT_FOUND, "")) is Outcome.CORRECT
    assert outcome_of(absent, _answer("Kaynakta yok, 42 olabilir.")) is Outcome.WRONG
    assert outcome_of(absent, Answer(AnswerKind.UNCONFIRMED, "")) is Outcome.UNCONFIRMED


def test_questions_without_an_answer_do_not_raise_the_right_count() -> None:
    replies = {"42": _answer("42"), NOT_IN_DOCUMENTS: Answer(AnswerKind.NOT_FOUND, "")}
    lines = summary(
        [
            measure(replace(QUESTION, expected=e), lambda *_, r=r: r, StandInModel(), None)
            for e, r in replies.items()
        ]
    )
    absent = lines.index("Cevabı belgede olmayan soru: 1")
    assert lines[0] == "Cevabı belgede olan soru: 1"
    assert lines[1] == lines[absent + 1] == "  doğru: 1"


@pytest.mark.parametrize(
    ("wrong_stopped", "correct_hidden", "stays"),
    [(1, 0, False), (2, 0, True), (2, 2, False), (3, 2, True), (2, 10, False)],
)
def test_judge_stays_only_if_it_helps_more_than_it_hides(
    wrong_stopped: int, correct_hidden: int, stays: bool
) -> None:
    assert Judged(20, wrong_stopped, correct_hidden).stays is stays


def test_source_needs_both_the_document_and_the_page() -> None:
    assert right_source(QUESTION, _answer("42"))
    assert right_source(QUESTION, _answer("42", page=4)) is False
    assert right_source(QUESTION, _answer("42", title="Kılavuz")) is False


class Judge:
    """Yalnız verilen metni içeren cevabı gizler."""

    def __init__(self, hides: str) -> None:
        self.hides = hides
        self.seen: list[str] = []

    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        self.seen.append(user)
        return json.dumps({"reason": "satır başka", "veto": self.hides in user.split("<cevap>")[1]})


class Down:
    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        raise ModelUnavailable("servis kapalı")


def _run(replies: Sequence[tuple[str, str]], judge: Model) -> list[str]:
    """(beklenen, cevap) çiftlerinin özeti."""
    return summary(
        [
            measure(
                replace(QUESTION, expected=expected),
                lambda *_, text=text: _answer(text),
                StandInModel(),
                judge,
            )
            for expected, text in replies
        ]
    )


def test_judge_effects_are_counted_apart() -> None:
    lines = _run([("42", "42 x"), ("42", "43 x"), ("42", "44"), ("", "45 x")], Judge("x"))

    assert "  doğru: 1" in lines and "  uyarısız yanlış: 2" in lines
    assert "Beklenen değeri olmayan, puanlanmayan: 1" in lines
    assert "Hakem 3 cevaba baktı" in lines
    assert "  Durdurduğu yanlış: 1" in lines and "  Gizlediği doğru: 1" in lines


def test_silent_judge_does_not_change_the_answers() -> None:
    lines = _run([("42", "42")], Down())
    assert "  doğru: 1" in lines and "Hakemin cevap vermediği: 1" in lines


def test_correct_answers_the_check_hides_are_counted() -> None:
    results = [
        measure(QUESTION, lambda *_, text=text: _hiding(text), StandInModel(), None)
        for text in ("Bel 42 cm.", "Bel 43 cm.")
    ]

    lines = summary(results)

    assert "Denetimin cümle gizlediği cevap: 2" in lines and "  Doğru cevabı gizlediği: 1" in lines


def _hiding(text: str) -> Answer:
    return Answer(AnswerKind.UNCONFIRMED, "", removed=(text,))


def test_failed_question_does_not_stop_the_run() -> None:
    def ask(text: str, model: Model) -> Answer:
        raise ModelUnavailable("servis kapalı")

    assert measure(QUESTION, ask, Down(), None).outcome is Outcome.FAILED


def test_list_is_asked_to_a_real_bot_and_written(db: psycopg.Connection, tmp_path: Path) -> None:
    def embed(texts: Sequence[str]) -> list[list[float]]:
        return [[1.0] * 1024 for _ in texts]

    load(db, embed)
    ids = db.execute(
        "SELECT (SELECT id FROM users WHERE name = 'Deneme 1'), "
        "(SELECT id FROM bots WHERE name = 'Dikim botu')"
    ).fetchone()
    assert ids is not None
    book = Workbook()
    book.worksheets[0].append(["No", "Soru", "Beklenen", "Belge", "Sayfa"])
    book.worksheets[0].append([1, "Metal dedektörünün hassasiyeti kaç mm?", "1,0", "el kitabı", 2])
    book.worksheets[0].append([2, "Yıllık izin kaç gün?", None, None, None])
    book.save(tmp_path / "sorular.xlsx")
    judge = Judge("yok")

    results = [
        measure(q, lambda t, m: answer(db, ids[0], ids[1], t, embed, m), StandInModel(), judge)
        for q in read_questions(tmp_path / "sorular.xlsx")
    ]
    write_results(tmp_path / "sonuc.xlsx", {"a/deneme": results})

    assert [result.outcome for result in results] == ["doğru", "beklenen yok"]
    assert results[0].right_source
    assert "<kaynaklar>" in judge.seen[0] and "<soru>" in judge.seen[0]
    rows = list(load_workbook(tmp_path / "sonuc.xlsx")["deneme"].values)
    assert rows[1][2:5] == ("1,0", results[0].answer, "doğru")


def test_list_with_other_columns_is_refused(tmp_path: Path) -> None:
    book = Workbook()
    book.worksheets[0].append(["Soru", "Cevap"])
    book.save(tmp_path / "a.xlsx")
    with pytest.raises(ValueError, match="Beklenen"):
        read_questions(tmp_path / "a.xlsx")
