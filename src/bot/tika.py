"""Belgeleri okuyan Apache Tika. Program onu bu bilgisayarda kendisi açar; ayrıca kurulum
ya da container gerekmez. Dosyalar bilgisayardan çıkmaz, yalnız resim sayfaları `vision.py`
üzerinden modele gider."""

import atexit
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

import httpx

from bot.tika_install import installed
from bot.vision import UNREAD_MARK, Eyes, ImageModel

PAGES_AT_ONCE = 4
"""Tika'nın aynı anda baktığı dosya ya da sayfa. Her biri 250 MB kadar bellek ister."""
_START_SECONDS = 60.0
_READ_SECONDS = 300.0
_WAITS = (1.0, 3.0, 0.0)
"""Bozuk bir dosya Tika'nın alt sürecini kapatırsa sonraki istek onun yeniden açılmasını bekler."""


_UNREAD_PAGE = f"<html><body><p>{UNREAD_MARK}</p></body></html>".encode()
_BRIDGE_PORT = 9996
_log = logging.getLogger(__name__)


class TikaFailed(Exception):
    """Tika çalışıyor ama bu dosyayı okuyamadı."""


_KEEPER = """
import os, subprocess, sys, threading
tika = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL)
threading.Thread(target=lambda: (os.read(0, 1), tika.terminate()), daemon=True).start()
tika.wait()
"""
"""Tika'yı açan küçük süreç. Uygulama zorla kapatılsa da aradaki boru kapanır, Tika açık kalmaz."""


class Tika(Protocol):
    @property
    def keeps_blank_rows(self) -> bool:
        """Eski Excel'in boş satırlarını veriyor mu; vermiyorsa satır numarası bilinemez."""
        ...

    def read(self, content: bytes) -> bytes:
        """Dosyanın içeriği, Tika'nın XHTML biçiminde. Resimler okunmaz."""
        ...

    def look(self, png: bytes) -> bytes:
        """Sayfa resminin içeriği aynı biçimde; Tika'nın görsel modülü modele okutur."""
        ...


class TikaServer:
    """İlk dosyada açılır, program kapanınca kapanır. `url` verilirse açılmaz, oradaki Tika
    kullanılır; onun ayarları bilinmez."""

    def __init__(self, eyes: Eyes, url: str = "") -> None:
        self._eyes = eyes
        self._starting = threading.Lock()
        self._url = url
        self._ours = not url

    @property
    def keeps_blank_rows(self) -> bool:
        return self._ours

    def read(self, content: bytes) -> bytes:
        return self._sent(content)

    def look(self, png: bytes) -> bytes:
        with self._eyes.expecting(png) as seen:
            try:
                content = self._sent(png)
            except TikaFailed as error:
                raise seen.failure or error from error
        if not seen.asked and not self._ours:
            # Köprüye bağlı olmayan Tika'nın OCR'ı kesirleri yanlış okur; sayfa okunmamış sayılır.
            return _UNREAD_PAGE
        if not seen.asked:  # Sessiz kalırsa sayfa boşmuş gibi görünürdü.
            raise ValueError("Belge okuyucu (Tika) sayfa resmini modele sormadı.")
        return content

    def _sent(self, content: bytes) -> bytes:
        with self._starting:
            self._url = self._url or self._started()
        address = f"{self._url}/tika/xml"
        try:
            for wait in _WAITS:
                response = httpx.put(address, content=content, timeout=_READ_SECONDS)
                if response.status_code != httpx.codes.SERVICE_UNAVAILABLE:
                    break
                time.sleep(wait)
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            raise TikaFailed(str(error)) from error
        except httpx.HTTPError as error:
            if self._ours:
                self._url = ""  # Sonraki dosyada yeniden açılır.
            raise ValueError(
                "Belge okuyucu (Tika) cevap vermiyor, biraz sonra yeniden dene."
            ) from error
        return response.content

    def _started(self) -> str:
        java, jar = installed()
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        folder = TemporaryDirectory(prefix="bot-tika-", ignore_cleanup_errors=True)
        config = Path(folder.name, "tika.json")
        config.write_text(json.dumps(_config(self._eyes.url)), encoding="utf-8")
        command = [
            sys.executable,
            "-c",
            _KEEPER,
            str(java),
            f"-Djava.io.tmpdir={folder.name}",
            "-jar",
            str(jar),
        ]
        command += ["-p", str(port), "-c", str(config)]
        # Excel'deki sayılar 1.234,50 biçiminde gelsin, yoksa 1,234 yanlış okunabilir. Ortam
        # değişkeniyle verilir: Tika dosyaları okuyan alt süreçlerine komuttaki ayarı geçirmiyor.
        language = f"{os.environ.get('JAVA_TOOL_OPTIONS', '')} -Duser.language=tr -Duser.country=TR"
        environment = {**os.environ, "JAVA_TOOL_OPTIONS": language}
        with Path(folder.name, "tika.log").open("wb") as log:
            process = subprocess.Popen(
                command,
                cwd=jar.parent,
                env=environment,
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=log,
            )

        def stop() -> None:
            process.communicate()  # Borunun kapanması bekçiye Tika'yı kapattırır.
            folder.cleanup()

        atexit.register(stop)
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + _START_SECONDS
        while time.monotonic() < deadline and process.poll() is None:
            try:
                httpx.get(f"{url}/version", timeout=2).raise_for_status()
                return url
            except httpx.HTTPError:
                time.sleep(0.2)
        raise ValueError("Belge okuyucu (Tika) açılamadı.")


def tika_server(model: ImageModel | None) -> TikaServer:
    """`TIKA_URL` tanımlıysa oradaki Tika, değilse kendi açtığımız. Dışarıdaki Tika resim sayfasını
    modele soracağı köprüye ağdan ulaşır, o yüzden adresi sabittir."""
    url = os.environ.get("TIKA_URL", "").rstrip("/")
    if not url:
        return TikaServer(Eyes(model))
    try:
        return TikaServer(Eyes(model, "0.0.0.0", _BRIDGE_PORT), url)
    except OSError:  # Ekran açıkken komutla yükleniyordur, köprü ekrandadır.
        _log.warning("%s adresi dolu, resim sayfaları okunmayacak.", _BRIDGE_PORT)
        return TikaServer(Eyes(model), url)


def _config(vision_url: str) -> dict[str, object]:
    return {
        "parsers": [
            {"office-parser": {"includeMissingRows": True, "extractThumbnail": False}},
            {"ooxml-parser": {"extractThumbnail": False}},
            {"pdf-parser": {"ocr": {"strategy": "NO_OCR"}}},
            {
                "openai-vlm-parser": {
                    "baseUrl": vision_url,
                    "model": "sayfa",
                    "timeoutMillis": int(_READ_SECONDS * 1000),
                    "maxRetries": 0,
                }
            },
            {"default-parser": {"exclude": ["tesseract-ocr-parser"]}},
        ],
        "pipes": {"numClients": PAGES_AT_ONCE},
    }


if __name__ == "__main__":  # Dışarıdaki Tika'nın ayar dosyası: python -m bot.tika http://app:9996
    print(json.dumps(_config(sys.argv[1]), indent=2))
