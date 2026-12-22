"""Gerçek model bağlanana kadar ekranı denemek için kurallı model. Cevap üretmez: soruyla en çok
kelimesi tutan cümleyi kaynaktan olduğu gibi alır. Cevap kalitesi bununla ölçülmez."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bot.text import fold_identifier

GENERAL_TEXT = "Bu bir deneme cevabı. Gerçek model bağlanınca burada genel bilgiyle cevap yazacak."
_SOURCE_RE = re.compile(r"^\[(\d+)\] Belge: (.+?) \| Yer: .*$", re.MULTILINE)
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_COMMON_WORDS = frozenset(
    fold_identifier("bir bu da de için hangi her ile kaç mi mu mü nasıl ne nedir olmalı ve").split()
)
_STEM_LENGTH = 4


@dataclass(frozen=True)
class _Candidate:
    score: int
    source: int
    title: str
    sentence: str


class StandInModel:
    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        fields = schema["properties"]
        if "statements" not in fields:
            return json.dumps(dict.fromkeys(fields, "") | {"text": GENERAL_TEXT})
        chosen = _inside(user, "kullanicinin_cevabi")
        question = _inside(user, "soru")
        words = _words(question)
        reply: dict[str, Any] = {"kind": "not_found", "statements": []}
        reply |= {
            name: "" for name in ("full_question", "question", "assumption") if name in fields
        }

        candidates = _candidates(_inside(user, "kaynaklar"), words)
        best = max((candidate.score for candidate in candidates), default=0)
        earlier = _inside(user, "onceki_soru")
        if earlier and best < max(2, len(words) / 2):
            # Tek başına bulunamayan soru, öncekinin devamı sayılır.
            question = f"{earlier} {question}"
            words = _words(question)
            candidates = _candidates(_inside(user, "kaynaklar"), words)
            best = max((candidate.score for candidate in candidates), default=0)
        if "full_question" in fields:
            reply["full_question"] = question
        if best < max(2, len(words) / 2):
            return json.dumps(reply)
        by_title = {c.title: c for c in reversed(candidates) if c.score == best}
        titles = sorted(by_title, key=lambda title: -_matches(_words(chosen), title))
        if len(titles) > 1 and "question" in fields:
            names = " / ".join(titles)
            asked = f"Hangi belgeye göre: {names}?"
            return json.dumps(reply | {"kind": "clarify", "question": asked})
        picked = by_title[titles[0]]
        if len(titles) > 1 and not _matches(_words(chosen), picked.title):
            reply["assumption"] = f"“{picked.title}” belgesini sorduğunu varsaydım."
        statement = {"source": picked.source, "quote": picked.sentence, "text": picked.sentence}
        return json.dumps(reply | {"kind": "answer", "statements": [statement]})


def _candidates(sources: str, words: set[str]) -> list[_Candidate]:
    # Ayraç iki grup yakaladığı için bölünen liste: baştaki boşluk, sonra (numara, ad, metin).
    parts = _SOURCE_RE.split(sources)[1:]
    return [
        _Candidate(_matches(words, sentence), int(number), title, sentence.strip())
        for number, title, text in zip(parts[::3], parts[1::3], parts[2::3], strict=True)
        for sentence in _SENTENCE_END_RE.split(text)
        if sentence.strip()
    ]


def _inside(text: str, tag: str) -> str:
    match = re.search(rf"<{tag}>\n(.*?)\n</{tag}>", text, re.DOTALL)
    return match.group(1) if match else ""


def _words(text: str) -> set[str]:
    """Kelimelerin ekleri atılmış sayılan ilk harfleri."""
    words = re.findall(r"\w+", fold_identifier(text))
    return {word[:_STEM_LENGTH] for word in words if word not in _COMMON_WORDS}


def _matches(words: set[str], text: str) -> int:
    return len(words & _words(text))
