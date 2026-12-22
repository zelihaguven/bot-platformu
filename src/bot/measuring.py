"""Soru listesini bota sorar, cevapları sayar ve Excel'e yazar.

    python -m bot.measuring sorular.xlsx --user 1 --bot 1 \\
        --model anthropic/claude-sonnet-5.6 --model anthropic/claude-haiku-5.5

Listenin sütunları: No, Soru, Beklenen, Belge, Sayfa. Cevabı belgelerde olmayan soruda Beklenen
"YOK" yazılır; doğrusu "bulamadım" demektir. Her soru her modele bir kez sorulur. Hakem
aynı cevaba sonradan bakar; hakemli ve hakemsiz sonuç böylece aynı cevaplar üzerinden sayılır.
Sonuç listenin yanına yazılır: müşteri adı içerebilir, repoya konmaz."""

import argparse
import os
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from statistics import median
from typing import Any

import httpx
import psycopg
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, ConfigDict, ValidationError

from bot.answering import Answer, AnswerKind, answer
from bot.ask import DEFAULT_MODEL
from bot.embedding import BgeM3
from bot.model import Model, ModelUnavailable, OpenRouter, OpenRouterClient
from bot.scoring import Outcome, Question, Result, judged, other_numbers, outcome_of, right_source

DEFAULT_JUDGE = "openai/gpt-6.1-terra"
"""Eski projedeki ölçümde doğru cevabı en az gizleyen hakem."""
_COLUMNS = ("No", "Soru", "Beklenen", "Belge", "Sayfa")
_JUDGE_PROMPT = Path(__file__).parent / "prompts" / "judge.md"

type Ask = Callable[[str, Model], Answer]


class _Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str
    veto: bool


class _Overheard:
    """Modele giden son mesajı saklar: hakem, cevabı yazan modelin gördüğü kaynakları görmeli."""

    def __init__(self, model: Model) -> None:
        self._model = model
        self.user = ""

    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        self.user = user
        return self._model.complete(system, user, schema)


def read_questions(path: Path) -> list[Question]:
    sheet = load_workbook(path, read_only=True, data_only=True).worksheets[0]
    header, *rows = [
        [str(cell).strip() if cell is not None else "" for cell in row]
        for row in sheet.iter_rows(max_col=len(_COLUMNS), values_only=True)
    ]
    if tuple(header) != _COLUMNS:
        raise ValueError(f"İlk satır şu sütunlar olmalı: {', '.join(_COLUMNS)}")
    return [
        Question(no, text, expected, document, frozenset(int(p) for p in pages.split(",") if p))
        for no, text, expected, document, pages in rows
        if text
    ]


def measure(question: Question, ask: Ask, model: Model, judge: Model | None) -> Result:
    overheard = _Overheard(model)
    started = time.perf_counter()
    try:
        reply = ask(question.text, overheard)
    except ModelUnavailable as error:
        seconds = time.perf_counter() - started
        return Result(question, Outcome.FAILED, str(error), (), None, (), None, "", seconds)
    seconds = time.perf_counter() - started
    if reply.kind is AnswerKind.GENERAL:
        raise ValueError("Botun belgesi yok; ölçülecek kaynaklı cevap vermez")

    verdict, reason = None, ""
    if judge and question.expected and reply.kind is AnswerKind.ANSWER:
        verdict, reason = _verdict(judge, overheard.user, reply)
    return Result(
        question,
        outcome_of(question, reply),
        reply.text,
        tuple(dict.fromkeys(f"{s.source.title}, {s.source.place}" for s in reply.sentences)),
        right_source(question, reply),
        other_numbers(question, reply),
        verdict,
        reason,
        seconds,
        reply.removed,
    )


def _verdict(judge: Model, seen: str, reply: Answer) -> tuple[bool | None, str]:
    """Hakeme ulaşılamazsa cevap sayılmaya devam eder, yalnız hakem sayımına katılmaz."""
    system = _JUDGE_PROMPT.read_text(encoding="utf-8")
    text = f"{reply.assumption} {reply.text}".strip().replace("<", "‹")
    try:
        raw = judge.complete(
            system, f"{seen}<cevap>\n{text}\n</cevap>\n", _Verdict.model_json_schema()
        )
        verdict = _Verdict.model_validate_json(raw)
    except (ModelUnavailable, ValidationError) as error:
        return None, f"Hakem cevap vermedi: {error}"
    return verdict.veto, verdict.reason


def summary(results: Sequence[Result]) -> list[str]:
    unscored = sum(r.outcome is Outcome.NO_EXPECTED for r in results)
    lines = _counted("Cevabı belgede olan soru", [r for r in results if r.question.answerable])
    absent = [r for r in results if not r.question.answerable]
    if absent:
        lines += _counted("Cevabı belgede olmayan soru", absent)
    elsewhere = sum(r.outcome is Outcome.CORRECT and r.right_source is False for r in results)
    lines += [
        f"  Doğru ama beklenen sayfadan değil: {elsewhere}",
        f"Beklenen değeri olmayan, puanlanmayan: {unscored}",
        f"Cevap süresi, ortanca: {median(result.seconds for result in results):.1f} sn",
    ]
    lines += [
        f"Denetimin cümle gizlediği cevap: {sum(bool(r.hidden) for r in results)}",
        f"  Doğru cevabı gizlediği: {sum(r.hid_correct for r in results)}",
    ]
    effect = judged(results)
    if effect.asked:
        lines += [
            f"Hakem {effect.asked} cevaba baktı",
            f"  Durdurduğu yanlış: {effect.wrong_stopped}",
            f"  Gizlediği doğru: {effect.correct_hidden}",
            f"  Kurala göre: {'kalır' if effect.stays else 'çıkar'}",
        ]
    unjudged = sum(r.vetoed is None and bool(r.veto_reason) for r in results)
    if unjudged:
        lines.append(f"Hakemin cevap vermediği: {unjudged}")
    return lines


def _counted(title: str, results: Sequence[Result]) -> list[str]:
    counts = Counter(r.outcome for r in results if r.outcome is not Outcome.NO_EXPECTED)
    lines = [f"{title}: {counts.total()}"]
    return lines + [f"  {o}: {counts[o]}" for o in Outcome if o is not Outcome.NO_EXPECTED]


def write_results(path: Path, by_model: Mapping[str, Sequence[Result]]) -> None:
    book = Workbook()
    book.remove(book.worksheets[0])
    for model, results in by_model.items():
        sheet = book.create_sheet(model.split("/")[-1][:31])
        sheet.append(
            [*_COLUMNS[:3], "Cevap", "Sonuç", "Kaynak", "Doğru sayfa", "Başka sayı"]
            + ["Hakem", "Hakemin gerekçesi", "Gizlenen cümleler", "Süre (sn)"]
        )
        for r in results:
            row = [r.question.number, r.question.text, r.question.expected, r.answer, r.outcome]
            row += ["; ".join(r.places), _yes_no(r.right_source), ", ".join(r.other_numbers)]
            row += [_yes_no(r.vetoed, "gizler", "geçirir"), r.veto_reason, " / ".join(r.hidden)]
            sheet.append([_as_text(cell) for cell in row] + [round(r.seconds, 1)])
        for column, width in zip(
            "ABCDEFGHIJKL", (6, 45, 18, 60, 15, 40, 12, 14, 10, 40, 40, 10), strict=True
        ):
            sheet.column_dimensions[column].width = width
        sheet.freeze_panes = "A2"
    book.save(path)


def _yes_no(value: bool | None, yes: str = "evet", no: str = "hayır") -> str:
    return "" if value is None else yes if value else no


def _as_text(cell: str) -> str:
    """Belgeden gelen metin Excel'de formül olarak çalışmasın."""
    return f"'{cell}" if cell.startswith("=") else str(cell)


def main() -> None:
    parser = argparse.ArgumentParser(description="Soru listesiyle botun cevaplarını ölçer")
    parser.add_argument("questions", type=Path)
    parser.add_argument("--user", type=int, required=True, help="soran kişi (users.id)")
    parser.add_argument("--bot", type=int, required=True, help="bot (bots.id)")
    parser.add_argument("--model", action="append", help="birden çok kez yazılabilir")
    parser.add_argument("--judge", default=DEFAULT_JUDGE, help='"" yazılırsa hakeme sorulmaz')
    parser.add_argument("--only", nargs="+", metavar="NO", help="yalnız bu sorular")
    options = parser.parse_args()

    questions = [
        q for q in read_questions(options.questions) if not options.only or q.number in options.only
    ]
    if not questions:
        raise SystemExit("Sorulacak soru yok")
    output = options.questions.with_name(f"{options.questions.stem}-sonuc-{time.time():.0f}.xlsx")
    embed = BgeM3()
    by_model: dict[str, list[Result]] = {}
    with psycopg.connect(os.environ["DATABASE_URL"]) as db, httpx.Client() as http:
        client = OpenRouterClient(http, os.environ["OPENROUTER_API_KEY"])
        judge = OpenRouter(client, options.judge) if options.judge else None

        def ask(text: str, model: Model) -> Answer:
            return answer(db, options.user, options.bot, text, embed, model)

        for name in options.model or [DEFAULT_MODEL]:
            results = by_model[name] = []
            for question in questions:
                results.append(measure(question, ask, OpenRouter(client, name), judge))
                print(f"{question.number}: {results[-1].outcome}", flush=True)
                # Her sorudan sonra yazılır: yarıda kalan ölçümün parası boşa gitmesin.
                write_results(output, by_model)
            print("\n".join([f"\n{name}", *summary(results), ""]))
    print(f"Cevaplar: {output}")


if __name__ == "__main__":
    main()
