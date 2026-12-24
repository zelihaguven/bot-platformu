"""Tika'yı ve onu çalıştıran Java'yı kendi klasörümüze indirir; bilgisayara bir şey kurulmaz,
yönetici izni gerekmez. İnen dosya, burada yazan özetle aynı değilse kullanılmaz."""

import hashlib
import os
import platform
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import httpx

_FOLDER = Path.home() / ".cache" / "bot-tika"
_TIKA = "tika-server-standard-4.3.0"
_TIKA_URL = f"https://archive.apache.org/dist/tika/4.3.0/{_TIKA}.zip"
_TIKA_SHA512 = (
    "352e8e0cb3bd4f42dcc1e85ac09438f28c4ef1939c411bff9d752f5f776fa356"
    "8396f419c5c0f31ed2f82c72087947c7859377b3e2c304e038ae9aeaf87b87af"
)
_JAVA_URL = (
    "https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13%2B9/"
    "OpenJDK21U-jre_{}_hotspot_21.0.13_9.{}"
)
_JAVA = {
    ("Windows", "AMD64"): (
        "x64_windows",
        "2332c0b4cff6bed722da3567c91d5e47568bcba863fa4945d0a8d6fc76158628",
    ),
    ("Linux", "x86_64"): (
        "x64_linux",
        "a535a1df9c6284d9618872984e026ae0352d1f7e9e0605425c0e6114f47351dd",
    ),
    ("Linux", "aarch64"): (
        "aarch64_linux",
        "b1734db7ade49c3f6acc6ae06233b8c2dd90e3e2f00f67000ae1c972aaa64d8c",
    ),
    ("Darwin", "arm64"): (
        "aarch64_mac",
        "225bab0a09491ef06835488cd942f5d2befa9a0410a2484f0c8bbcf7506ec09a",
    ),
    ("Darwin", "x86_64"): (
        "x64_mac",
        "c909674b1c10c261b9a3fb7e9c0efebd303e33f88a4fe84be7135b5e2d711f89",
    ),
}
"""Eclipse Temurin'in tam sürümü. Küçültülmüş Java'larda Türkçe sayı biçimi yok: Excel'deki
1.234,50 değeri 1,234.50 geliyordu."""


def installed() -> tuple[Path, Path]:
    """Java programı ve Tika'nın dosyası. İlk çağrıda 115 MB kadar iner, sonrakilerde beklemez."""
    machine = (platform.system(), platform.machine())
    if machine not in _JAVA:
        raise ValueError(f"Belge okuyucu (Tika) bu bilgisayarda çalışmıyor: {' '.join(machine)}")
    build, sha256 = _JAVA[machine]
    java_url = _JAVA_URL.format(build, "zip" if machine[0] == "Windows" else "tar.gz")
    tika = _unpacked(_TIKA, _TIKA_URL, "sha512", _TIKA_SHA512)
    java = _unpacked("java-21.0.13", java_url, "sha256", sha256)
    program = "java.exe" if machine[0] == "Windows" else "java"
    return next(java.glob(f"**/bin/{program}")), tika / f"{_TIKA}.jar"


def _unpacked(name: str, url: str, method: str, expected: str) -> Path:
    folder = _FOLDER / name
    if folder.exists():
        return folder
    try:
        content = httpx.get(url, timeout=120, follow_redirects=True).raise_for_status().content
    except httpx.HTTPError as error:
        raise ValueError("Belge okuyucu (Tika) indirilemedi, internete bağlanıp dene.") from error
    if hashlib.new(method, content).hexdigest() != expected:
        raise ValueError("İndirilen belge okuyucu (Tika) beklenen dosya değil, kullanılmadı.")
    _FOLDER.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=_FOLDER) as temporary:
        archive, unpacked = Path(temporary, "archive"), Path(temporary, "content")
        archive.write_bytes(content)
        if url.endswith(".zip"):
            with ZipFile(archive) as zipped:
                zipped.extractall(unpacked)
        else:
            with tarfile.open(archive) as packed:
                packed.extractall(unpacked, filter="data")
        # Yarıda kalan kurulum bitmiş sanılmasın: klasör adını ancak tamamlanınca alır.
        os.replace(unpacked, folder)
    return folder


if __name__ == "__main__":  # Container kurulurken önceden iner.
    installed()
