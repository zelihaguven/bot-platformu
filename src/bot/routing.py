"""Ana ekranda bot seçmeden sorulan sorunun hangi bota gideceğini bulur."""

import psycopg

from bot.embedding import Embed, question_vectors

_CLOSE = 0.8
"""En iyi bota bu oranda yaklaşan bot da sorulur. 42 gerçek soruda, 6 botta da 22 botta da 39'u
doğru bota gitti, 3'ünde soruldu, yanlış giden olmadı. 0.9'da biri yanlış gitti."""
_CHOICES = 3


def bots_for(db: psycopg.Connection, user_id: int, question: str, embed: Embed) -> list[int]:
    """Tek bot dönerse soru ona gider, birkaç bot dönerse kişi seçer. Boşsa uygun bot bulunamadı:
    belgesiz botu arama bulamaz. Kişinin tek botu varsa aranmaz."""
    usable = [bot for (bot,) in db.execute("SELECT usable_bots(%s)", (user_id,)).fetchall()]
    if len(usable) < 2:
        return usable
    (vector,), _ = question_vectors(embed, [question])
    found = db.execute(
        "SELECT bot_id, score FROM find_bots(%s, %s, %s)", (user_id, vector, question)
    ).fetchall()
    return [bot for bot, score in found if float(score) >= _CLOSE * float(found[0][1])][:_CHOICES]
