"""Testler gerçek Tika ile çalışır, ilk kullanımda iner. Yalnız modelin cevabı hazırdır."""

from bot.model import ModelUnavailable
from bot.tika import TikaServer
from bot.vision import UNREAD_MARK, Eyes


class ScriptedModel:
    def __init__(self) -> None:
        self.reply: str | ModelUnavailable = UNREAD_MARK
        self.asked = 0

    def read_image(self, system: str, png: bytes) -> str:
        assert png.startswith(b"\x89PNG")
        self.asked += 1
        if isinstance(self.reply, ModelUnavailable):
            raise self.reply
        return self.reply


MODEL = ScriptedModel()
"""Her testten önce hiçbir resmi okuyamaz hale döner (conftest.py)."""
TIKA = TikaServer(Eyes(MODEL))
