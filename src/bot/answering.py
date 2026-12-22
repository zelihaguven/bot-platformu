"""Soru akışı: izinli arama, kısa cevap, kaynak denetimi."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from itertools import zip_longest
from pathlib import Path
from typing import Any, Literal

import psycopg
from pydantic import BaseModel, ConfigDict, ValidationError

from bot.cell_bond import Names, names_in, table_labels
from bot.document import SECTION_SEPARATOR
from bot.embedding import Embed
from bot.model import Model, ModelUnavailable, NoInternet
from bot.text import numbers_in, product_codes
from bot.verifying import is_quoted, problems

NOT_FOUND_TEXT = "Belgelerde bulamadım."
UNREADABLE_TEXT = "Okunabilen belge yok."
UNCLEAR_TEXT = "Soruyu anlayamadım. Başka türlü yazıp yeniden sorar mısın?"
UNCONFIRMED_TEXT = "Bir cevap buldum ama doğrulayamadım. Kaynaktan bak."
_SOURCE_LIMIT = 8
_SHOWN_WITHOUT_ANSWER = 3
"""Cevap verilemeyince gösterilen kaynak. 23 gerçek sorunun 20'sinde doğru sayfa ilk 3'teydi."""
_PROMPTS = Path(__file__).parent / "prompts"


class AnswerKind(StrEnum):
    ANSWER = "answer"
    CLARIFY = "clarify"
    UNCLEAR = "unclear"
    """Ne sorulduğu hiç anlaşılmadı; kişi soruyu baştan sorar."""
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
    understood: str = ""
    """Önceki konuşmayla tamamlanan soru. Cevabın üstünde yazar: bot yanlış anladıysa kişi görür."""
    removed: tuple[str, ...] = ()
    """Kaynağıyla tutmadığı için gösterilmeyen cümleler; ekranda yalnız sayısı yazar."""
    look_at: tuple[tuple[Source, str], ...] = ()
    """Cevap doğrulanamadıysa kişinin bakacağı kaynaklar ve varsa oradaki alıntı."""
    absent_codes: tuple[str, ...] = ()
    """Sorulan ama gösterilen bir cümlenin kaynağında yazmayan kodlar; ekranda uyarı olur."""
    question: str = ""
    """Sorunun tek başına anlaşılan hali; sonraki soruda `Earlier.question` olur."""
    documents_withheld: bool = False
    """Bulunamadı ve marketplace'ten alınan botun asıl halinde kişinin göremediği belge vardı."""
    searched: tuple[Source, ...] = ()
    """Modele giden kaynaklar; ölçüm, bulunamayan cevabın nerede kaybolduğuna bununla bakar."""


@dataclass(frozen=True)
class Earlier:
    """Açık sohbetteki bir önceki soru ve cevap. Tarayıcıdan gelir, sunucuda kaydedilmez."""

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
    kind: Literal["answer", "unclear", "not_found"]
    statements: list[_Statement]


class _FirstReply(_Reply):
    kind: Literal["answer", "clarify", "unclear", "not_found"]
    question: str
    statements: list[_Statement]


class _FollowUpReply(_Reply):
    full_question: str
    """Cevaptan önce yazılır: model önce neyin sorulduğunu çözsün."""
    kind: Literal["answer", "clarify", "unclear", "not_found"]
    question: str
    statements: list[_Statement]


class _GeneralReply(_Reply):
    text: str


class _GeneralFollowUpReply(_Reply):
    full_question: str
    text: str


class _Check:
    """Bir cevabın bütün cümleleri için ortak bilgi."""

    def __init__(self, db: psycopg.Connection, known: Names) -> None:
        self._db = db
        self._known = known

    def passes(self, statement: _Statement, source: Source) -> bool:
        return not problems(
            statement.text,
            statement.quote,
            source.text,
            source.title,
            source.section,
            self._known,
            self._labels(source.document_id),
        )

    def _labels(self, document_id: int) -> dict[str, frozenset[str]]:
        """Belgenin tamamına bakılır: benzer adlı alan aramanın getirmediği bir satırda olabilir.
        İzin aramada denetlendi; belge kaynaklar arasındaysa kişi onu görüyordur."""
        rows = self._db.execute(
            "SELECT content FROM chunks WHERE document_id = %s AND content LIKE '%%|%%'",
            (document_id,),
        )
        return table_labels(row[0] for row in rows)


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
        "SELECT instructions, uses_documents, documents_withheld FROM bots "
        "WHERE id = %s AND id IN (SELECT usable_bots(%s))",
        (bot_id, user_id),
    ).fetchone()
    if bot is None:
        raise PermissionError("Bu bot yok ya da sana açık değil")
    instructions, uses_documents, withheld = bot
    joined = f"{earlier.question} {question}" if earlier else question
    sources: list[Source] = []
    if uses_documents:
        # Devam sorusu iki türlü aranır: önceki soruyla birlikte ("peki 40 beden?") ve tek başına
        # (konu değişmiş olabilir).
        texts = [joined] if earlier is None or earlier.clarifying else [joined, question]
        sources = _search(db, user_id, bot_id, texts, embed)
        if not sources:
            empty = _without_sources(db, user_id, bot_id)
            return replace(empty, question=joined, documents_withheld=withheld)
    asked = _asked_text(question, earlier)
    try:
        if uses_documents:
            user = _source_text(sources) + asked
            # Netleştirmenin cevabı ilk soruyla birlikte okunur ("bel kaç?", "M").
            words = joined if earlier and earlier.clarifying else question
            check = _Check(db, names_in((s.text for s in sources), words, joined))
            reply = _from_sources(model, instructions, user, sources, check, words, earlier)
        else:
            reply = _general(model, instructions, asked, earlier)
    except ModelUnavailable as error:
        raise Unanswered(error, sources) from error
    return replace(
        reply,
        question=reply.question or joined,
        documents_withheld=withheld and reply.kind is AnswerKind.NOT_FOUND,
        searched=tuple(sources),
    )


def _general(model: Model, instructions: str, user: str, earlier: Earlier | None) -> Answer:
    if earlier is None:
        first = _ask(model, "general", instructions, user, _GeneralReply)
        return Answer(AnswerKind.GENERAL, first.text)
    reply = _ask(model, "general", instructions, user, _GeneralFollowUpReply)
    return Answer(AnswerKind.GENERAL, reply.text, question=reply.full_question.strip())


def _from_sources(
    model: Model,
    instructions: str,
    user: str,
    sources: Sequence[Source],
    check: _Check,
    user_words: str,
    earlier: Earlier | None,
) -> Answer:
    full_question = ""
    reply: _FirstReply | _FollowUpReply | _FinalReply
    if earlier and earlier.clarifying:
        reply = _ask(model, "answer", instructions, user, _FinalReply)
        full_question = reply.full_question.strip()
    elif earlier:
        reply = _ask(model, "answer", instructions, user, _FollowUpReply)
        full_question = reply.full_question.strip()
    else:
        reply = _ask(model, "answer", instructions, user, _FirstReply)
    if reply.kind == "unclear":
        return Answer(AnswerKind.UNCLEAR, UNCLEAR_TEXT)
    if not isinstance(reply, _FinalReply) and reply.kind == "clarify" and reply.question.strip():
        return Answer(AnswerKind.CLARIFY, reply.question.strip(), question=full_question)
    checked = _checked(reply.statements if reply.kind == "answer" else [], sources, check)
    if checked.kind is AnswerKind.ANSWER and full_question.casefold() != user_words.casefold():
        checked = replace(checked, understood=full_question)
    return _with_absent_codes(checked, user_words, full_question)


def _with_absent_codes(reply: Answer, words: str, full_question: str) -> Answer:
    """Modelin tamamladığı soruya da bakılır: "peki 40 beden?" sorusunda kod önceki sorudadır."""
    asked = product_codes(f"{full_question} {words}")
    absent = {
        code
        for source in {sentence.source for sentence in reply.sentences}
        for code in asked.keys() - product_codes(f"{source.title} {source.section} {source.text}")
    }
    spellings = tuple(spelling for code, spelling in asked.items() if code in absent)
    return replace(reply, question=full_question, absent_codes=spellings)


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
    statements: Sequence[_Statement],
    sources: Sequence[Source],
    check: _Check,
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
            look_at[source, statement.quote if is_quoted(statement.quote, source.text) else ""] = (
                None
            )
        if source and check.passes(statement, source):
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
        removed=tuple(removed),
    )
