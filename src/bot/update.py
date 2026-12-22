"""Eski veritabanını verisi silinmeden bugünkü tablolara geçirir: önce yedek, sonra güncellemeler.

    python -m bot.update

Her güncelleme dosyasının ilk satırı, uygulanmışsa doğru çıkan koşuldur. Hangi güncellemelerin
yapıldığı ayrıca kaydedilmez: elle güncellenmiş ya da yeni kurulmuş veritabanı da böyle tanınır."""

import io
import locale
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import psycopg

UPDATES = Path(__file__).parents[2] / "db" / "updates"
BACKUPS = Path.home() / "bot-yedekleri"
_CONDITION = "-- Uygulandıysa: "


class UpdateFailed(Exception):
    """Güncelleme yapılmadı, veritabanı eski halinde."""


def pending_updates(db: psycopg.Connection, folder: Path = UPDATES) -> list[Path]:
    """Uygulanmamış güncellemeler, uygulanacakları sırayla."""
    known = db.execute(
        "SELECT EXISTS (SELECT FROM pg_attribute WHERE attrelid = to_regclass('chunks') "
        "AND attname = 'numbers_unconfirmed')"
    ).fetchone()
    if known != (True,):
        raise UpdateFailed(
            "Bu veritabanında bot tabloları yok ya da güncellenemeyecek kadar eski. "
            "DATABASE_URL doğru veritabanını mı gösteriyor?"
        )
    return [path for path in sorted(folder.glob("*.sql")) if not _applied(db, path)]


def apply_updates(db: psycopg.Connection, updates: list[Path]) -> None:
    """Hepsini tek işlemde uygular: biri hata verirse hiçbiri kalmaz."""
    with db.transaction():
        db.execute("SET LOCAL lock_timeout = '10s'")
        for path in updates:
            try:
                db.execute(path.read_bytes())
            except psycopg.errors.LockNotAvailable as error:
                raise UpdateFailed(
                    "Veritabanını başka bir program kullanıyor. Bot ekranını kapatıp yeniden dene."
                ) from error
            except psycopg.Error as error:
                raise UpdateFailed(f"{path.name}: {error}") from error
            if not _applied(db, path):
                raise UpdateFailed(f"{path.name} çalıştı ama ilk satırındaki koşul doğru çıkmadı.")


def back_up(db: psycopg.Connection, folder: Path = BACKUPS) -> Path:
    """Veritabanının tamamını yeni bir dosyaya yazar. `pg_restore` ile geri yüklenir."""
    folder.mkdir(parents=True, exist_ok=True)
    backup = folder / f"{db.info.dbname}-{datetime.now():%Y-%m-%d-%H%M%S}.dump"
    command = [_pg_dump(db), "--format=custom", "--no-password", f"--dbname={db.info.dsn}"]
    # Şifre komut satırında görünmesin. Dosyayı Python açar: Windows'ta pg_dump, adında Türkçe
    # harf olan klasöre yazamayabilir.
    with backup.open("xb") as file:
        result = subprocess.run(
            command,
            stdout=file,
            stderr=subprocess.PIPE,
            env=os.environ | {"PGPASSWORD": db.info.password},
        )
    if result.returncode:
        backup.unlink()
        reason = result.stderr.decode(errors="replace").strip()
        raise UpdateFailed(f"Yedek alınamadı: {reason}")
    return backup


def _applied(db: psycopg.Connection, path: Path) -> bool:
    first = path.read_text(encoding="utf-8").partition("\n")[0]
    if not first.startswith(_CONDITION):
        raise UpdateFailed(f"{path.name}: ilk satır '{_CONDITION}<koşul>' olmalı.")
    condition = first.removeprefix(_CONDITION)
    return db.execute(f"SELECT {condition}".encode()).fetchone() == (True,)


def _pg_dump(db: psycopg.Connection) -> str:
    """Çalışan sunucunun kendi `pg_dump`'ı, sürümü tuttuğu için; bu bilgisayarda yoksa PATH'teki."""
    try:
        row = db.execute(
            "SELECT convert_to(setting, 'UTF8') FROM pg_config WHERE name = 'BINDIR'"
        ).fetchone()
    except psycopg.errors.InsufficientPrivilege:
        row = None
    beside = shutil.which("pg_dump", path=row[0].decode(locale.getencoding())) if row else None
    found = beside or shutil.which("pg_dump")
    if found is None:
        raise UpdateFailed(
            "Yedek alınamadı: pg_dump bulunamadı. PostgreSQL araçlarını PATH'e ekle."
        )
    return found


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")  # Türkçe harf yazamayan Windows penceresi
    try:
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as db:
            updates = pending_updates(db)
            if not updates:
                print(f"{db.info.dbname} veritabanı güncel, bir şey değiştirilmedi.")
                return
            print(f"Yedek: {back_up(db)}", flush=True)
            apply_updates(db, updates)
            print(f"{db.info.dbname} veritabanına uygulandı:")
            for path in updates:
                print(f"  {path.name}")
    except UpdateFailed as error:
        sys.exit(f"Güncellenmedi, veritabanı eski halinde. {error}")


if __name__ == "__main__":
    main()
