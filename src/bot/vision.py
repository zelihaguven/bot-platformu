"""Tika'nın görsel modülü ile dil modeli arasındaki köprü. Tika isteğe "veri saklanmasın" şartını
yazamıyor; sayfa resmi buraya gelir ve modele o şartla buradan gider. Tika anahtarı da bilmez."""

import base64
import json
import logging
import os
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import groupby
from pathlib import Path
from typing import Protocol

import httpx

from bot.model import ModelUnavailable, OpenRouter, OpenRouterClient, ReplyIncomplete

UNREAD_MARK = "(okunamadı)"
_PROMPT = Path(__file__).parent / "prompts" / "page.md"
_DEFAULT_MODEL = "anthropic/claude-sonnet-5.6"
_log = logging.getLogger(__name__)


class ImageModel(Protocol):
    def read_image(self, system: str, png: bytes) -> str: ...


@dataclass
class Seen:
    asked: bool = False
    failure: ModelUnavailable | None = None
    """Tika nedenini söylemeden "okunamadı" der; asıl neden burada kalır."""


class _Server(ThreadingHTTPServer):
    # Aynı adresi iki program birden alırsa resimler yanlış programa gider. Windows'ta buna
    # `allow_reuse_address` de izin verir; öbür sistemlerde yalnız kapanan programın adresini
    # hemen yeniden kullandırır.
    allow_reuse_port = False
    allow_reuse_address = os.name != "nt"


class Eyes:
    """Yalnız beklenen resmi modele yollar. Tika, Word ya da sunum içindeki her resmi de sorar;
    onlar boş döner, para harcanmaz."""

    def __init__(self, model: ImageModel | None, host: str = "127.0.0.1", port: int = 0) -> None:
        self._model = model
        self._expected: list[tuple[bytes, Seen]] = []
        self._server = _Server((host, port), self._handler())
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @contextmanager
    def expecting(self, png: bytes) -> Iterator[Seen]:
        waiting = (png, Seen())
        self._expected.append(waiting)
        try:
            yield waiting[1]
        finally:
            self._expected.remove(waiting)

    def _markdown(self, png: bytes) -> str:
        seen = next((seen for picture, seen in self._expected if picture == png), None)
        if seen is None:
            return " "
        seen.asked = True
        if self._model is None:
            return UNREAD_MARK
        try:
            return tidy(self._model.read_image(_PROMPT.read_text(encoding="utf-8"), png)) or " "
        except ReplyIncomplete:
            return UNREAD_MARK
        except ModelUnavailable as error:
            seen.failure = error
            raise

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        markdown = self._markdown

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                """Tika açılırken modelin yerinde olup olmadığına bakar; cevap yoksa hiç sormaz."""
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self) -> None:
                asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                parts = asked["messages"][0]["content"]
                url = next(p["image_url"]["url"] for p in parts if p["type"] == "image_url")
                try:
                    text = markdown(base64.b64decode(url.partition(",")[2]))
                except Exception as error:
                    _log.warning("Sayfa resmi okunamadı: %s", error)
                    self.send_error(502)
                    return
                choice = {"message": {"content": text}, "finish_reason": "stop"}
                body = json.dumps({"choices": [choice]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                pass

        return Handler


def page_model() -> ImageModel | None:
    """Anahtar yoksa resim sayfaları okunmaz, belgede okunamadı diye görünür."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        return None
    return OpenRouter(OpenRouterClient(httpx.Client(), key), _DEFAULT_MODEL)


def tidy(markdown: str) -> str:
    """Tika Markdown'ı yorumlar: "2*3*4" yıldızsız, "12. dikiş" numarasız, alt alta satırlar tek
    satır kalırdı. Başlık (#) ve tablo (|) dışında hiçbir işaret yorumlanmaz."""
    blocks = []
    lines = (line.strip() for line in markdown.splitlines())
    for in_table, group in groupby(lines, lambda line: line.startswith("|")):
        found = [re.sub(r"(?<!\\)([*_~`<&])", r"\\\1", line) for line in group if line]
        if in_table:
            blocks.append("\n".join(_even_table(found)))
            continue
        for line in found:
            line = re.sub(r"^(\d+)([.)])(?=\s)", r"\1\\\2", line)
            blocks.append(re.sub(r"^([-+>=])", r"\\\1", line))
    return "\n\n".join(blocks)


def _even_table(rows: list[str]) -> list[str]:
    """Hücre sayısı başlıkla tutmayan satır varsa başlık da sıradan satır olur: Tika fazla hücreyi
    atar, eksik satırda değer yanlış sütun adının altına düşerdi."""
    widths = {len(re.findall(r"(?<!\\)\|", row.removesuffix("|"))) for row in rows}
    if len(widths) == 1:
        return rows
    width = max(widths)
    body = [row for row in rows if not re.fullmatch(r"[|:\s-]+", row)]
    return ["|" + " |" * width, "|" + "---|" * width, *body]
