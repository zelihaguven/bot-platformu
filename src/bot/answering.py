"""Soru akışı: izinli arama, kısa cevap, kaynak denetimi."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import psycopg
from pydantic import BaseModel, ConfigDict, ValidationError

from bot.document import SECTION_SEPARATOR
from bot.embedding import Embed
from bot.model import Model, ModelUnavailable
from bot.text import canon_chars

NOT_FOUND_TEXT = "Belgelerde bulamadım."
UNREADABLE_TEXT = "Okunabilen belge yok."
_SOURCE_LIMIT = 8
_PROMPTS = Path(__file__).parent / "prompts"
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_UNIT_RE = re.compile(rf"({_NUMBER_RE.pattern})\s*(mm|cm|m|µm|mg|g|kg|nm|bar|kpa|psi|°c|°f)(?!\w)")
"""İki dilde aynı yazılan birimler; "saat" ile "hours" gibi çevrilenler karşılaştırılmaz."""


class AnswerKind(StrEnum):
    ANSWER = "answer"
    CLARIFY = "clarify"
    NOT_FOUND = "not_found"
    UNREADABLE = "unreadable"
    """Kişinin görebildiği belgelerin hiçbirinden metin okunamamış."""
    GENERAL = "general"
    """Belgesiz botun cevabı; ekranda "Genel bilgi" etiketi taşır."""


@dataclass(frozen=True)
class Source:
    title: str
    page: int | None
    section: str
    sheet_row: int | None
    text: str
    document_id: int
    chunk_id: int

    @property
    def place(self) -> str:
        """Kullanıcının belgede açıp bakacağı yer."""
        if self.page is not None:
            return f"sayfa {self.page}"
        if self.sheet_row is not None:
            return f"{self.section.split(SECTION_SEPARATOR)[0]} sayfası, satır {self.sheet_row}"
        return self.section


@dataclass(frozen=True)
class Sentence:
    text: str
    source: Source
    quote: str


@dataclass(frozen=True)
class Answer:
    kind: AnswerKind
    text: str
    sentences: tuple[Sentence, ...] = ()
    assumption: str = ""
    removed: tuple[str, ...] = ()
    """Kaynağında bulunmadığı için gösterilmeyen cümleler; ölçümde sayılır."""


@dataclass(frozen=True)
class Clarification:
    """Botun daha önce sorduğu tek soru. Verilirse bot yeniden soramaz."""

    first_question: str
    asked: str


class _Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Statement(_Reply):
    source: int
    quote: str
    text: str


class _FinalReply(_Reply):
    kind: Literal["answer", "not_found"]
    statements: list[_Statement]
    assumption: str


class _FirstReply(_Reply):
    kind: Literal["answer", "clarify", "not_found"]
    question: str
    statements: list[_Statement]


class _GeneralReply(_Reply):
    text: str


def answer(
    db: psycopg.Connection,
    user_id: int,
    bot_id: int,
    question: str,
    embed: Embed,
    model: Model,
    clarification: Clarification | None = None,
) -> Answer:
    """`clarification` verilirse `question` kullanıcının o soruya cevabıdır."""
    bot = db.execute(
        "SELECT instructions, EXISTS (SELECT FROM bot_documents WHERE bot_id = bots.id) "
        "FROM bots WHERE id = %s AND id IN (SELECT usable_bots(%s))",
        (bot_id, user_id),
    ).fetchone()
    if bot is None:
        raise PermissionError("Bu bot yok ya da sana açık değil")
    instructions, has_documents = bot
    asked = _tagged("soru", question)
    if clarification:
        asked = (
            _tagged("soru", clarification.first_question)
            + _tagged("netlestirme", clarification.asked)
            + _tagged("kullanicinin_cevabi", question)
        )
    if not has_documents:
        general = _ask(model, "general", instructions, asked, _GeneralReply)
        return Answer(AnswerKind.GENERAL, general.text)

    searched = f"{clarification.first_question} {question}" if clarification else question
    sources = _search(db, user_id, bot_id, searched, embed)
    if not sources:
        # Anlam araması parçası olan her belgeden sonuç verir; sonuç yoksa parça da yoktur.
        sees_document = db.execute(
            "SELECT FROM searchable_documents(%s, %s) LIMIT 1", (user_id, bot_id)
        ).fetchone()
        if sees_document is not None:
            return Answer(AnswerKind.UNREADABLE, UNREADABLE_TEXT)
        return Answer(AnswerKind.NOT_FOUND, NOT_FOUND_TEXT)
    user = _source_text(sources) + asked
    if clarification:
        final = _ask(model, "answer", instructions, user, _FinalReply)
        return _checked(final.statements, sources, final.assumption)
    first = _ask(model, "answer", instructions, user, _FirstReply)
    if first.kind == "clarify" and first.question.strip():
        return Answer(AnswerKind.CLARIFY, first.question.strip())
    return _checked(first.statements if first.kind == "answer" else [], sources)


def _search(
    db: psycopg.Connection, user_id: int, bot_id: int, words: str, embed: Embed
) -> list[Source]:
    rows = db.execute(
        "SELECT title, page, section, sheet_row, content, document_id, chunk_id "
        "FROM search_chunks(%s, %s, %s, %s, %s)",
        (user_id, bot_id, str(embed([words])[0]), words, _SOURCE_LIMIT),
    )
    return [Source(*row) for row in rows]


def _ask[T: _Reply](model: Model, prompt: str, instructions: str, user: str, reply: type[T]) -> T:
    system = (_PROMPTS / f"{prompt}.md").read_text(encoding="utf-8")
    if instructions.strip():
        system += "\n" + _tagged("bot_talimati", instructions)
    schema: dict[str, Any] = reply.model_json_schema()
    try:
        return reply.model_validate_json(model.complete(system, user, schema))
    except ValidationError as error:
        raise ModelUnavailable("Model beklenen biçimde cevap vermedi") from error


def _tagged(tag: str, text: str) -> str:
    """Metin kendi etiketini kapatıp talimat gibi görünemesin diye "<" değiştirilir."""
    return f"<{tag}>\n{text.replace('<', '‹')}\n</{tag}>\n"


def _source_text(sources: Sequence[Source]) -> str:
    parts = [
        f"[{number}] Belge: {source.title} | Yer: {source.place} | Bölüm: {source.section}\n"
        f"{source.text}"
        for number, source in enumerate(sources, 1)
    ]
    return _tagged("kaynaklar", "\n\n".join(parts))


def _checked(
    statements: Sequence[_Statement], sources: Sequence[Source], assumption: str = ""
) -> Answer:
    """Alıntısı kaynağında, sayıları alıntısında geçmeyen cümle gösterilmez. İlk cümle cevabın
    kendisidir; o düşerse kalanlar tek başına yanıltacağı için hiçbiri gösterilmez."""
    kept: list[Sentence] = []
    removed: list[str] = []
    for statement in statements:
        source = sources[statement.source - 1] if 0 < statement.source <= len(sources) else None
        if source and _supported(statement, source):
            kept.append(Sentence(statement.text.strip(), source, statement.quote))
        else:
            removed.append(statement.text)
    if not kept or kept[0].text != statements[0].text.strip():
        return Answer(AnswerKind.NOT_FOUND, NOT_FOUND_TEXT, removed=tuple(removed))
    return Answer(
        AnswerKind.ANSWER,
        " ".join(sentence.text for sentence in kept),
        tuple(kept),
        assumption.strip(),
        tuple(removed),
    )


def _supported(statement: _Statement, source: Source) -> bool:
    quote = _plain(statement.quote)
    # Cümle belgeyi adıyla anabilir; adın dışında kalan her sayı alıntıda geçmelidir.
    text = _plain(statement.text).replace(_plain(source.title), " ")
    return (
        bool(quote)
        and bool(text.strip())
        and _contains_whole(_plain(source.text), quote)
        and _numbers(text) <= _numbers(quote)
        and not _changes_unit(text, quote)
    )


def _contains_whole(text: str, quote: str) -> bool:
    """Alıntı sözcüğün ya da sayının ortasından kesilemez: "15 mm" içinde "5 mm" yoktur."""
    start = r"(?<!\w)(?<!\d[.,])" if quote[0].isalnum() else ""
    end = r"(?!\w)(?![.,]\d)" if quote[-1].isalnum() else ""
    return re.search(start + re.escape(quote) + end, text) is not None


def _changes_unit(text: str, quote: str) -> bool:
    """Alıntıda "3 mm" yazan değer cümlede "3 cm" olamaz. Alıntıda birimi yazmayan sayıya
    bakılmaz: birim tablo başlığından gelebilir."""
    quoted = _units(quote)
    return any(
        number in quoted and not units <= quoted[number] for number, units in _units(text).items()
    )


def _units(text: str) -> dict[str, set[str]]:
    units: dict[str, set[str]] = {}
    for number, unit in _UNIT_RE.findall(text):
        units.setdefault(number.replace(",", "."), set()).add(unit)
    return units


def _plain(text: str) -> str:
    return " ".join(canon_chars(text).replace("‹", "<").casefold().split())


def _numbers(text: str) -> set[str]:
    return {number.replace(",", ".") for number in _NUMBER_RE.findall(canon_chars(text))}
