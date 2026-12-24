"""Bota komut satırından soru sorar."""

import argparse
import os

import httpx
import psycopg

from bot.answering import Answer, AnswerKind, Earlier, answer
from bot.embedding import embedder
from bot.model import ModelUnavailable, OpenRouter, OpenRouterClient

DEFAULT_MODEL = "anthropic/claude-sonnet-5.6"


def as_text(reply: Answer) -> str:
    """Cevabı etiketi ve kaynaklarıyla yazar; aynı yer bir kez geçer."""
    if reply.kind is AnswerKind.GENERAL:
        return f"[Genel bilgi] {reply.text}"
    lines = [f"Şunu anladım: {reply.understood}"] if reply.understood else []
    lines.append(reply.text)
    places = dict.fromkeys((s.source.title, s.source.place) for s in reply.sentences)
    lines += [f"Kaynak: {title}" + (f", {place}" if place else "") for title, place in places]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Bota soru sorar")
    parser.add_argument("question")
    parser.add_argument("--user", type=int, required=True, help="soran kişi (users.id)")
    parser.add_argument("--bot", type=int, required=True, help="bot (bots.id)")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    options = parser.parse_args()

    embed = embedder()
    with psycopg.connect(os.environ["DATABASE_URL"]) as db, httpx.Client() as http:
        model = OpenRouter(OpenRouterClient(http, os.environ["OPENROUTER_API_KEY"]), options.model)
        try:
            reply = answer(db, options.user, options.bot, options.question, embed, model)
            print(as_text(reply))
            if reply.kind is AnswerKind.CLARIFY:
                asked = Earlier(options.question, reply.text, clarifying=True)
                reply = answer(db, options.user, options.bot, input("> "), embed, model, asked)
                print(as_text(reply))
        except PermissionError as error:
            raise SystemExit(str(error)) from error
        except ModelUnavailable as error:
            raise SystemExit(f"Şu an cevap veremiyorum. {error}") from error


if __name__ == "__main__":
    main()
