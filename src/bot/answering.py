"""Soru akışı: izinli arama, kısa cevap, kaynak denetimi."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from itertools import zip_longest
from pathlib import Path
from typing import Any, Literal

import psycopg
from pydantic import BaseModel, ConfigDict, ValidationError

from bot.document import SECTION_SEPARATOR
from bot.embedding import Embed
from bot.model import Model, ModelUnavailable, NoInternet
from bot.text import NUMBER_RE, canon_chars, numbers_in

NOT_FOUND_TEXT = "Belgelerde bulamadım."
UNREADABLE_TEXT = "Okunabilen belge yok."
UNCONFIRMED_TEXT = "Bir cevap buldum ama doğrulayamadım. Kaynaktan bak."
_SOURCE_LIMIT = 8
_SHOWN_WITHOUT_ANSWER = 3
"""Cevap verilemeyince gösterilen kaynak. 23 gerçek sorunun 20'sinde doğru sayfa ilk 3'teydi."""
_PROMPTS = Path(__file__).parent / "prompts"
_UNIT_RE = re.compile(rf"({NUMBER_RE.pattern})\s*(mm|cm|m|µm|mg|g|kg|nm|bar|kpa|psi|°c|°f)(?!\w)")
"""İki dilde aynı yazılan birimler; "saat" ile "hours" gibi çevrilenler karşılaştırılmaz."""


class AnswerKind(StrEnum):
    ANSWER = "answer"
    CLARIFY = "clarify"
    NOT_FOUND = "not_found"
    UNCONFIRMED = "unconfirmed"
    """Model cevap verdi ama cevabı kaynağıyla tutmadı; yerine kaynağın kendisi gösterilir."""
    UNREADABLE = "unreadable"
    """Kişinin görebildiği belgelerin hiçbirinden metin okunamamış."""
    GENERAL = "general"
    """Hiç belge bağlanmamış botun cevabı; ekranda "Genel bilgi" etiketi taşır."""


@dataclass(frozen=True)
class Source:
    title: str
    page: int | None
    section: str
    sheet_row: int | None
    text: str
    document_id: int
    chunk_id: int
    numbers_unconfirmed: bool
    """Değer yalnız sayfanın resminden okundu; sesli okunmaz, ekranda uyarıyla gösterilir."""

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

    @property
    def unconfirmed(self) -> bool:
        """Sayısı yalnız sayfanın resminden okundu: yanlış okunmuş olabilir, ekranda uyarı taşır."""
        return self.source.numbers_unconfirmed and bool(numbers_in(f"{self.text} {self.quote}"))


@dataclass(frozen=True)
class Answer:
    kind: AnswerKind
    text: str
    sentences: tuple[Sentence, ...] = ()
    assumption: str = ""
    removed: tuple[str, ...] = ()
    """Kaynağıyla tutmadığı için gösterilmeyen cümleler; ekranda yalnız sayısı yazar."""
    look_at: tuple[tuple[Source, str], ...] = ()
    """Cevap doğrulanamadıysa kişinin bakacağı kaynaklar ve varsa oradaki alıntı."""
    question: str = ""
    """Sorunun tek başına anlaşılan hali; sonraki soruda `Earlier.question` olur."""


@dataclass(frozen=True)
class Earlier:
    """Açık sohbetteki bir önceki soru ve cevap. Sayfada durur, hiçbir yere kaydedilmez."""

    question: str
    reply: str
    clarifying: bool = False
    """`reply` botun netleştirme sorusudur, yeni soru onun cevabıdır. Bot yeniden soramaz."""


class Unanswered(ModelUnavailable):
    """Modele ulaşılamadı; arama bu bilgisayarda çalıştığı için bulunan yerler yine gösterilir."""

    def __init__(self, cause: ModelUnavailable, found: Sequence[Source]) -> None:
        super().__init__(str(cause))
        self.no_internet = isinstance(cause, NoInternet)
        self.look_at = tuple((source, "") for source in found[:_SHOWN_WITHOUT_ANSWER])


class _Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Statement(_Reply):
    source: int
    quote: str
    text: str


class _FinalReply(_Reply):
    full_question: str
    kind: Literal["answer", "not_found"]
    statements: list[_Statement]
    assumption: str


class _FirstReply(_Reply):
    kind: Literal["answer", "clarify", "not_found"]
    question: str
    statements: list[_Statement]


class _FollowUpReply(_Reply):
    full_question: str
    """Cevaptan önce yazılır: model önce neyin sorulduğunu çözsün."""
    kind: Literal["answer", "clarify", "not_found"]
    question: str
    statements: list[_Statement]


class _GeneralReply(_Reply):
    text: str


class _GeneralFollowUpReply(_Reply):
    full_question: str
    text: str


def answer(
    db: psycopg.Connection,
    user_id: int,
    bot_id: int,
    question: str,
    embed: Embed,
    model: Model,
    earlier: Earlier | None = None,
) -> Answer:
    bot = db.execute(
        "SELECT instructions, uses_documents FROM bots "
        "WHERE id = %s AND id IN (SELECT usable_bots(%s))",
        (bot_id, user_id),
    ).fetchone()
    if bot is None:
        raise PermissionError("Bu bot yok ya da sana açık değil")
    instructions, uses_documents = bot
    joined = f"{earlier.question} {question}" if earlier else question
    sources: list[Source] = []
    if uses_documents:
        # Devam sorusu iki türlü aranır: önceki soruyla birlikte ("peki 40 beden?") ve tek başına
        # (konu değişmiş olabilir).
        texts = [joined] if earlier is None or earlier.clarifying else [joined, question]
        sources = _search(db, user_id, bot_id, texts, embed)
        if not sources:
            return replace(_without_sources(db, user_id, bot_id), question=joined)
    asked = _asked_text(question, earlier)
    try:
        if uses_documents:
            user = _source_text(sources) + asked
            reply = _from_sources(model, instructions, user, sources, earlier)
        else:
            reply = _general(model, instructions, asked, earlier)
    except ModelUnavailable as error:
        raise Unanswered(error, sources) from error
    return reply if reply.question else replace(reply, question=joined)


def _general(model: Model, instructions: str, user: str, earlier: Earlier | None) -> Answer:
    if earlier is None:
        first = _ask(model, "general", instructions, user, _GeneralReply)
        return Answer(AnswerKind.GENERAL, first.text)
    reply = _ask(model, "general", instructions, user, _GeneralFollowUpReply)
    return Answer(AnswerKind.GENERAL, reply.text, question=reply.full_question.strip())


def _from_sources(
    model: Model, instructions: str, user: str, sources: Sequence[Source], earlier: Earlier | None
) -> Answer:
    if earlier and earlier.clarifying:
        final = _ask(model, "answer", instructions, user, _FinalReply)
        checked = _checked(final.statements, sources, final.assumption)
        return replace(checked, question=final.full_question.strip())
    full_question = ""
    reply: _FirstReply | _FollowUpReply
    if earlier:
        reply = _ask(model, "answer", instructions, user, _FollowUpReply)
        full_question = reply.full_question.strip()
    else:
        reply = _ask(model, "answer", instructions, user, _FirstReply)
    if reply.kind == "clarify" and reply.question.strip():
        return Answer(AnswerKind.CLARIFY, reply.question.strip(), question=full_question)
    checked = _checked(reply.statements if reply.kind == "answer" else [], sources)
    return replace(checked, question=full_question)


def _without_sources(db: psycopg.Connection, user_id: int, bot_id: int) -> Answer:
    # Anlam araması parçası olan her belgeden sonuç verir; sonuç yoksa parça da yoktur.
    sees_document = db.execute(
        "SELECT FROM searchable_documents(%s, %s) LIMIT 1", (user_id, bot_id)
    ).fetchone()
    if sees_document is not None:
        return Answer(AnswerKind.UNREADABLE, UNREADABLE_TEXT)
    return Answer(AnswerKind.NOT_FOUND, NOT_FOUND_TEXT)


def _asked_text(question: str, earlier: Earlier | None) -> str:
    if earlier is None:
        return _tagged("soru", question)
    if earlier.clarifying:
        return (
            _tagged("soru", earlier.question)
            + _tagged("netlestirme", earlier.reply)
            + _tagged("kullanicinin_cevabi", question)
        )
    return (
        _tagged("onceki_soru", earlier.question)
        + _tagged("onceki_cevap", earlier.reply)
        + _tagged("soru", question)
    )


def _search(
    db: psycopg.Connection, user_id: int, bot_id: int, texts: Sequence[str], embed: Embed
) -> list[Source]:
    """Her metnin en iyi parçaları, sırayla birer birer. Sayı bölüşülmez: bölüşülünce konu değişen
    gerçek soruların daha azında doğru sayfa geliyordu (42 soruda 41 yerine 36)."""
    found = [
        db.execute(
            "SELECT title, page, section, sheet_row, content, document_id, chunk_id, "
            "numbers_unconfirmed FROM search_chunks(%s, %s, %s, %s, %s)",
            (user_id, bot_id, str(vector), text, _SOURCE_LIMIT),
        ).fetchall()
        for text, vector in zip(texts, embed(texts), strict=True)
    ]
    rows = dict.fromkeys(row for rank in zip_longest(*found) for row in rank if row)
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
    kendisidir; o düşerse kalanlar tek başına yanıltacağı için hiçbiri gösterilmez, kişi kaynağa
    yönlendirilir."""
    if not statements:
        return Answer(AnswerKind.NOT_FOUND, NOT_FOUND_TEXT)
    kept: list[Sentence] = []
    removed: list[str] = []
    look_at: dict[tuple[Source, str], None] = {}
    for statement in statements:
        source = sources[statement.source - 1] if 0 < statement.source <= len(sources) else None
        if source:
            look_at[source, statement.quote if _quoted(statement.quote, source) else ""] = None
        if source and _supported(statement, source):
            kept.append(Sentence(statement.text.strip(), source, statement.quote))
        else:
            removed.append(statement.text)
    if not kept or kept[0].text != statements[0].text.strip():
        found = tuple(look_at) or tuple((s, "") for s in sources[:_SHOWN_WITHOUT_ANSWER])
        return Answer(
            AnswerKind.UNCONFIRMED, UNCONFIRMED_TEXT, removed=tuple(removed), look_at=found
        )
    return Answer(
        AnswerKind.ANSWER,
        " ".join(sentence.text for sentence in kept),
        tuple(kept),
        assumption.strip(),
        tuple(removed),
    )


def _quoted(quote: str, source: Source) -> bool:
    return bool(_plain(quote)) and _contains_whole(_plain(source.text), _plain(quote))


def _supported(statement: _Statement, source: Source) -> bool:
    quote = _plain(statement.quote)
    # Cümle belgeyi adıyla anabilir; adın dışında kalan her sayı alıntıda geçmelidir.
    text = _plain(statement.text).replace(_plain(source.title), " ")
    return (
        _quoted(statement.quote, source)
        and bool(text.strip())
        and numbers_in(text) <= numbers_in(quote)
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
