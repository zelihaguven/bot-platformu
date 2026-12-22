"""Ana ekranda bot seçmeden sorulan sorunun hangi bota gideceğini bulur."""

import psycopg

from bot.embedding import Embed

_CLOSE = 0.9
"""En iyi bota bu oranda yaklaşan bot da sorulur. 42 gerçek soru 6 bota dağıtılınca 38'i doğru bota
gitti, 4'ünde soruldu, yanlış giden olmadı. 1'de biri yanlış gitti, 0.7'de 7'sinde soruldu."""
_CHOICES = 3


def bots_for(db: psycopg.Connection, user_id: int, question: str, embed: Embed) -> list[int]:
    """Tek bot dönerse soru ona gider, birkaç bot dönerse kişi seçer. Boşsa uygun bot bulunamadı:
    belgesiz botu arama bulamaz. Kişinin tek botu varsa aranmaz."""
    usable = [bot for (bot,) in db.execute("SELECT usable_bots(%s)", (user_id,)).fetchall()]
    if len(usable) < 2:
        return usable
    (vector,) = embed([question])
    found = db.execute(
        "SELECT bot_id, score FROM find_bots(%s, %s, %s)", (user_id, str(vector), question)
    ).fetchall()
    return [bot for bot, score in found if float(score) >= _CLOSE * float(found[0][1])][:_CHOICES]
