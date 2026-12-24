"""Soru akışı: izinli arama, kısa cevap, cümle cümle kaynak."""

from collections.abc import Generator, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from itertools import zip_longest
from pathlib import Path
from typing import Any, Literal

import psycopg
from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic_core import from_json

from bot.document import SECTION_SEPARATOR
from bot.embedding import Embed, question_vectors
from bot.model import Model, ModelUnavailable, NoInternet
from bot.tables import CELL_SEPARATOR
from bot.text import numbers_in, product_codes
from bot.vision import UNREAD_MARK

NOT_FOUND_TEXT = "Belgelerde bulamadım."
UNREADABLE_TEXT = "Okunabilen belge yok."
UNCLEAR_TEXT = "Soruyu anlayamadım. Başka türlü yazıp yeniden sorar mısın?"
ABOUT_TEXT = "Bana şu belgelerle ilgili soru sorabilirsin:"
_SOURCE_LIMIT = 14
"""Modele giden yer sayısı. Bütün giden tablo tek yer sayılır."""
_NAMED_LIMIT = 12
"""Bunun, soruda numarası geçen belgelere ayrılanı. Kalanı bütün belgelerden gelir: "7041502'nin
etiketi nereye dikilir?" sorusunun cevabı müşterinin kılavuzunda olabilir."""
_CANDIDATES = 60
"""Aramanın verebildiği en çok parça: anlamla 30, kelimeyle 30."""
_WHOLE_TABLE = 40
"""Bundan çok parçalı yer bütün gitmez, yalnız bulunan satırları gider: uzun Excel sayfası."""
_TABLE_TEXT = 9_000
"""Tablolar, modele giden metin bu kadar harfi geçmedikçe bütün gider. 67 gerçek soruda doğru
değer, 8 yer ve 40 parça sınırıyla 59 soruda gidiyordu, böyle 65 soruda. 6 bin harfte 64."""
_SHOWN_WITHOUT_ANSWER = 3
"""Cevap verilemeyince gösterilen kaynak. 23 gerçek sorunun 20'sinde doğru sayfa ilk 3'teydi."""
_PROMPTS = Path(__file__).parent / "prompts"


class AnswerKind(StrEnum):
    ANSWER = "answer"
    CLARIFY = "clarify"
    UNCLEAR = "unclear"
    """Ne sorulduğu hiç anlaşılmadı; kişi soruyu baştan sorar."""
    NOT_FOUND = "not_found"
    UNREADABLE = "unreadable"
    """Kişinin görebildiği belgelerin hiçbirinden metin okunamamış."""
    GENERAL = "general"
    """Hiç belge bağlanmamış botun cevabı; ekranda "Genel bilgi" etiketi taşır."""
    ABOUT = "about"
    """Selam ya da "hangi belgeler var?"; belgelerin adları `Answer.documents`tadır."""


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
    """Değer yalnız sayfanın resminden okundu."""

    @property
    def place(self) -> str:
        """Kullanıcının belgede açıp bakacağı yer."""
        if self.page is not None:
            return f"sayfa {self.page}"
        if self.sheet_row is not None:
            return f"{self.section.split(SECTION_SEPARATOR)[0]} sayfası, satır {self.sheet_row}"
        return self.section or "başlıksız metin"


@dataclass(frozen=True)
class Sentence:
    text: str
    source: Source
    quote: str

    @property
    def unconfirmed(self) -> bool:
        """Dayandığı yerde okunamayan bir değer var: komşusu da yanlış okunmuş olabilir."""
        return self.from_picture and UNREAD_MARK in self.source.text

    @property
    def from_picture(self) -> bool:
        """Sayısı yalnız sayfanın resminden okundu; ekranda not olur, sesli okunmaz."""
        return self.source.numbers_unconfirmed and bool(numbers_in(f"{self.text} {self.quote}"))


@dataclass(frozen=True)
class Answer:
    kind: AnswerKind
    text: str
    sentences: tuple[Sentence, ...] = ()
    understood: str = ""
    """Önceki konuşmayla tamamlanan soru. Cevabın üstünde yazar: bot yanlış anladıysa kişi görür."""
    absent_codes: tuple[str, ...] = ()
    """Sorulan ama gösterilen bir cümlenin kaynağında yazmayan kodlar; ekranda uyarı olur."""
    question: str = ""
    """Sorunun tek başına anlaşılan hali; sonraki soruda `Earlier.question` olur."""
    documents_withheld: bool = False
    """Bulunamadı ve marketplace'ten alınan botun asıl halinde kişinin göremediği belge vardı."""
    searched: tuple[Source, ...] = ()
    """Modele giden kaynaklar; ölçüm, bulunamayan cevabın nerede kaybolduğuna bununla bakar."""
    documents: tuple[str, ...] = ()

    @property
    def nearby(self) -> tuple[Source, ...]:
        """Cevap bulunamadıysa kişinin açıp bakabileceği en yakın yerler."""
        return _nearest(self.searched) if self.kind is AnswerKind.NOT_FOUND else ()


@dataclass(frozen=True)
class Earlier:
    """Açık sohbetteki bir önceki soru ve cevap. Tarayıcıdan gelir, sunucuda kaydedilmez."""

    question: str
    reply: str
    clarifying: bool = False
    """`reply` botun netleştirme sorusudur, yeni soru onun cevabıdır. Bot yeniden soramaz."""


class Unanswered(ModelUnavailable):
    """Modele ulaşılamadı; kelimeyle bulunan yerler yine gösterilir."""

    def __init__(self, cause: ModelUnavailable, found: Sequence[Source]) -> None:
        super().__init__(str(cause))
        self.no_internet = isinstance(cause, NoInternet)
        self.look_at = tuple((source, "") for source in _nearest(found))


def _nearest(sources: Sequence[Source]) -> tuple[Source, ...]:
    """İlk farklı yerler: bir tablonun satırları aynı sayfayı üç kez göstermesin."""
    places: dict[tuple[int, str], Source] = {}
    for source in sources:
        places.setdefault((source.document_id, source.place), source)
    return tuple(places.values())[:_SHOWN_WITHOUT_ANSWER]


class _Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Statement(_Reply):
    source: int
    quote: str
    text: str


class _FinalReply(_Reply):
    full_question: str
    kind: Literal["answer", "unclear", "not_found", "about"]
    statements: list[_Statement]


class _FirstReply(_Reply):
    kind: Literal["answer", "clarify", "unclear", "not_found", "about"]
    question: str
    statements: list[_Statement]


class _FollowUpReply(_Reply):
    full_question: str
    """Cevaptan önce yazılır: model önce neyin sorulduğunu çözsün."""
    kind: Literal["answer", "clarify", "unclear", "not_found", "about"]
    question: str
    statements: list[_Statement]


class _GeneralReply(_Reply):
    text: str


class _GeneralFollowUpReply(_Reply):
    full_question: str
    text: str


type Written[T] = Generator[str, None, T]
"""Yazıldıkça cevabın metnine eklenen parçaları verir, bitince asıl sonucu döndürür."""


def answer(
    db: psycopg.Connection,
    user_id: int,
    bot_id: int,
    question: str,
    embed: Embed,
    model: Model,
    earlier: Earlier | None = None,
) -> Answer:
    writing = write_answer(db, user_id, bot_id, question, embed, model, earlier)
    while True:
        try:
            next(writing)
        except StopIteration as finished:
            reply: Answer = finished.value
            return reply


def write_answer(
    db: psycopg.Connection,
    user_id: int,
    bot_id: int,
    question: str,
    embed: Embed,
    model: Model,
    earlier: Earlier | None = None,
) -> Written[Answer]:
    """Akan parçalar ön izlemedir; geçerli olan dönen cevaptır."""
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
            reply = yield from _from_sources(model, instructions, user, sources, words, earlier)
        else:
            reply = yield from _general(model, instructions, asked, earlier)
    except ModelUnavailable as error:
        raise Unanswered(error, sources) from error
    return replace(
        reply,
        question=reply.question or joined,
        documents_withheld=withheld and reply.kind is AnswerKind.NOT_FOUND,
        documents=tuple(_titles(db, user_id, bot_id).values())
        if reply.kind is AnswerKind.ABOUT
        else (),
        searched=tuple(sources),
    )


def _general(
    model: Model, instructions: str, user: str, earlier: Earlier | None
) -> Written[Answer]:
    if earlier is None:
        first = yield from _ask(model, "general", instructions, user, _GeneralReply)
        return Answer(AnswerKind.GENERAL, first.text)
    reply = yield from _ask(model, "general", instructions, user, _GeneralFollowUpReply)
    return Answer(AnswerKind.GENERAL, reply.text, question=reply.full_question.strip())


def _from_sources(
    model: Model,
    instructions: str,
    user: str,
    sources: Sequence[Source],
    user_words: str,
    earlier: Earlier | None,
) -> Written[Answer]:
    full_question = ""
    reply: _FirstReply | _FollowUpReply | _FinalReply
    if earlier and earlier.clarifying:
        reply = yield from _ask(model, "answer", instructions, user, _FinalReply)
        full_question = reply.full_question.strip()
    elif earlier:
        reply = yield from _ask(model, "answer", instructions, user, _FollowUpReply)
        full_question = reply.full_question.strip()
    else:
        reply = yield from _ask(model, "answer", instructions, user, _FirstReply)
    if reply.kind == "unclear":
        return Answer(AnswerKind.UNCLEAR, UNCLEAR_TEXT)
    if reply.kind == "about":
        return Answer(AnswerKind.ABOUT, ABOUT_TEXT)
    if not isinstance(reply, _FinalReply) and reply.kind == "clarify" and reply.question.strip():
        return Answer(AnswerKind.CLARIFY, reply.question.strip(), question=full_question)
    sourced = _with_sources(reply.statements if reply.kind == "answer" else [], sources)
    if sourced.kind is AnswerKind.ANSWER and full_question.casefold() != user_words.casefold():
        sourced = replace(sourced, understood=full_question)
    return _with_absent_codes(sourced, user_words, full_question)


def _with_absent_codes(reply: Answer, words: str, full_question: str) -> Answer:
    """Modelin tamamladığı soruya da bakılır: "peki 40 beden?" sorusunda kod önceki sorudadır."""
    if not reply.sentences:
        return replace(reply, question=full_question)
    asked = product_codes(f"{full_question} {words}")
    written = [
        asked.keys() & product_codes(f"{source.title} {source.section} {source.text}")
        for source in {sentence.source for sentence in reply.sentences}
    ]
    # İki model birlikte sorulunca her kaynakta yalnız kendi kodu yazar; bu eksik sayılmaz.
    absent = asked.keys() - set().union(*written) if all(written) else asked.keys()
    spellings = tuple(spelling for code, spelling in asked.items() if code in absent)
    return replace(reply, question=full_question, absent_codes=spellings)


def _without_sources(db: psycopg.Connection, user_id: int, bot_id: int) -> Answer:
    readable = db.execute(
        "SELECT EXISTS (SELECT FROM chunks WHERE document_id = d) "
        "FROM searchable_documents(%s, %s) d",
        (user_id, bot_id),
    ).fetchall()
    if readable and (True,) not in readable:
        return Answer(AnswerKind.UNREADABLE, UNREADABLE_TEXT)
    return Answer(AnswerKind.NOT_FOUND, NOT_FOUND_TEXT)


def _titles(db: psycopg.Connection, user_id: int, bot_id: int) -> dict[int, str]:
    rows = db.execute(
        "SELECT id, title FROM documents WHERE id IN (SELECT searchable_documents(%s, %s)) "
        "ORDER BY title, id",
        (user_id, bot_id),
    ).fetchall()
    return dict(rows)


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
    vectors, failure = question_vectors(embed, texts)
    titles = _titles(db, user_id, bot_id)

    def found(text: str, vector: str | None, named: list[int] | None) -> list[Source]:
        rows = db.execute(
            "SELECT title, page, section, sheet_row, content, document_id, chunk_id, "
            "numbers_unconfirmed FROM search_chunks(%s, %s, %s, %s, %s, %s)",
            (user_id, bot_id, vector, text, _CANDIDATES, named),
        )
        return [Source(*row) for row in rows]

    ranks = []
    for text, vector in zip(texts, vectors, strict=True):
        named = _named_in(text, titles)
        places = _places(db, found(text, vector, named), _NAMED_LIMIT) if named else []
        ranks.append(_places(db, found(text, vector, None), _SOURCE_LIMIT, places))
    places = [place for rank in zip_longest(*ranks) for place in rank if place]
    if failure and not places:  # Anlamıyla aranmadan "bulamadım" denmez.
        raise Unanswered(failure, [])
    return list(dict.fromkeys(source for place in places for source in place))


def _named_in(text: str, titles: dict[int, str]) -> list[int]:
    """Adındaki model numarası ya da kodu soruda geçen belgeler."""
    asked = product_codes(text).keys()
    return [document for document, title in titles.items() if asked & product_codes(title).keys()]


def _places(
    db: psycopg.Connection,
    found: Sequence[Source],
    limit: int,
    before: Sequence[list[Source]] = (),
) -> list[list[Source]]:
    """`before`dan sonra gelen en iyi yerler, sırayla. Bir satırı bulunan tablo, aynı sayfa ve
    bölümdeki yazılarla birlikte bütün gelir: aramada "5000 adet" ile "3200 - 10000" satırı
    eşleşmiyor, doğru satırı tabloya bakan model seçer. Belgenin izni aramada denetlenmiştir,
    yalnız o belgeden okunur."""
    tables = _tables(db, [source for source in found if CELL_SEPARATOR in source.text])
    places = list(before)
    sent = {source.chunk_id for place in places for source in place}
    length = sum(len(source.text) for place in places for source in place)
    for source in found:
        if len(places) == limit:
            break
        if source.chunk_id in sent:
            continue
        table = [row for row in tables.get(_table_of(source), []) if row.chunk_id not in sent]
        fits = length + sum(len(row.text) for row in table) <= _TABLE_TEXT
        place = table if table and fits else [source]
        places.append(place)
        sent.update(row.chunk_id for row in place)
        length += sum(len(row.text) for row in place)
    return places


type _Table = tuple[int, int | None, str]


def _table_of(source: Source) -> _Table:
    return source.document_id, source.page, source.section


def _tables(db: psycopg.Connection, rows: Sequence[Source]) -> dict[_Table, list[Source]]:
    """Satırların bulunduğu yerlerin bütün parçaları, belgedeki sırayla; çok uzun yer gelmez."""
    parts = db.execute(
        "SELECT title, page, section, sheet_row, content, document_id, id, numbers_unconfirmed "
        "FROM (SELECT c.*, d.title, "
        "count(*) OVER (PARTITION BY c.document_id, c.page, c.section) AS size "
        "FROM chunks c JOIN documents d ON d.id = c.document_id "
        "WHERE c.document_id = ANY(%s)) parts WHERE size <= %s ORDER BY id",
        (list({row.document_id for row in rows}), _WHOLE_TABLE),
    )
    tables: dict[_Table, list[Source]] = {_table_of(row): [] for row in rows}
    for part in (Source(*row) for row in parts):
        if _table_of(part) in tables:
            tables[_table_of(part)].append(part)
    return tables


def _ask[T: _Reply](
    model: Model, prompt: str, instructions: str, user: str, reply: type[T]
) -> Written[T]:
    system = (_PROMPTS / f"{prompt}.md").read_text(encoding="utf-8")
    if instructions.strip():
        system += "\n" + _tagged("bot_talimati", instructions)
    schema: dict[str, Any] = reply.model_json_schema()
    raw = shown = ""
    for part in model.stream(system, user, schema):
        raw += part
        text = _text_so_far(raw)
        if len(text) > len(shown):
            yield text[len(shown) :]
            shown = text
    try:
        return reply.model_validate_json(raw)
    except ValidationError as error:
        raise ModelUnavailable("Model beklenen biçimde cevap vermedi") from error


def _text_so_far(raw: str) -> str:
    """Yarım JSON'daki cevap cümleleri. Cümle, kaynağı ve alıntısı yazıldıktan sonra gelir."""
    try:
        reply = from_json(raw, allow_partial="trailing-strings")
    except ValueError:
        return ""
    if not isinstance(reply, dict):
        return ""
    if "statements" not in reply:
        return str(reply.get("text", ""))
    texts = [statement.get("text", "") for statement in reply["statements"]]
    return " ".join(text for text in texts if text) if reply.get("kind") == "answer" else ""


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


def _with_sources(statements: Sequence[_Statement], sources: Sequence[Source]) -> Answer:
    """Cümleler modelin gösterdiği kaynakla birlikte, içerikleri denetlenmeden gösterilir."""
    if not statements:
        return Answer(AnswerKind.NOT_FOUND, NOT_FOUND_TEXT)
    if not all(0 < statement.source <= len(sources) for statement in statements):
        raise ModelUnavailable("Model olmayan bir kaynak gösterdi")
    sentences = tuple(
        Sentence(statement.text.strip(), sources[statement.source - 1], statement.quote)
        for statement in statements
    )
    return Answer(AnswerKind.ANSWER, " ".join(s.text for s in sentences), sentences)
