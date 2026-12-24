"""Yüklenen dosyaların sırası. Yükleyen kişi beklemez: dosya veritabanına konur, arkada çalışan tek
okuyucu sırayla kütüphaneye geçirir. Bitenin kaydı silinir, belge botta görünür; okunamayanın
kaydı nedeniyle kalır.

Okuyucu ekranla aynı programda çalışır. Aynı veritabanıyla ikinci bir ekran açılırsa, açılış
birincinin okuduğu belgeyi yeniden sıraya koyar; belge iki kez okunur ama bozulmaz."""

import logging
import time
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import Literal

import psycopg
from psycopg.rows import class_row

from bot.building import read_bot
from bot.embedding import Embed
from bot.ingest import add_document, readable_kinds
from bot.model import ModelUnavailable
from bot.reading import PageReader

type Visibility = Literal["private", "department", "company"]

_NAME_BYTES = 200
_TRIES = 2
"""Okurken programı kapatan dosya her açılışta yeniden kapatmasın."""
_PAUSE = 1.0
"""Saniye. Sıra boşken veritabanına bu aralıkla bakılır."""
_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Upload:
    id: int
    name: str
    state: Literal["waiting", "reading", "failed"]
    message: str
    """Okunamadıysa nedeni."""


def audience(
    db: psycopg.Connection, user_id: int, bot_id: int, visibility: Visibility
) -> tuple[Visibility, str | None]:
    """Belgeyi görecekler ve departman. Şirket botununkini botu kullanabilenler görür."""
    read_bot(db, user_id, bot_id)
    row = db.execute(
        "SELECT b.owner_id IS NULL, b.department, u.department FROM bots b, users u "
        "WHERE b.id = %s AND u.id = %s",
        (bot_id, user_id),
    ).fetchone()
    assert row is not None
    company, bot_department, own_department = row
    if company:
        return ("department" if bot_department else "company"), bot_department
    if visibility != "department":
        return visibility, None
    if not own_department:
        raise ValueError("Departmanın yazılı değil, belge departmana açılamaz.")
    return visibility, own_department


def file_name(given: str | None) -> str:
    """Belgenin adı dosya adından gelir; tarayıcının yolladığı klasör yolu atılır."""
    name = PureWindowsPath(given or "").name
    if not name or "\0" in name or len(name.encode()) > _NAME_BYTES:
        raise ValueError(f"Dosya adı boş ya da çok uzun: {name[:60]}")
    return name


def queue_upload(
    db: psycopg.Connection,
    user_id: int,
    bot_id: int,
    name: str,
    content: bytes,
    visibility: Visibility = "private",
) -> None:
    """Aynı adlı dosyanın sırada bekleyen ya da okunamamış hali varsa yenisi yerine geçer."""
    visibility, department = audience(db, user_id, bot_id, visibility)
    kind = Path(name).suffix.lower()
    failure = None if kind in readable_kinds() else f"Bu dosya türü yüklenemiyor: {kind or name}"
    with db.transaction():
        db.execute(
            "DELETE FROM uploads WHERE bot_id = %s AND name = %s "
            "AND (started_at IS NULL OR failure IS NOT NULL)",
            (bot_id, name),
        )
        db.execute(
            "INSERT INTO uploads (bot_id, user_id, name, content, visibility, department, failure) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (bot_id, user_id, name, b"" if failure else content, visibility, department, failure),
        )


def bot_uploads(db: psycopg.Connection, user_id: int, bot_id: int) -> list[Upload]:
    """Botun henüz belgeye dönüşmemiş dosyaları, yükleniş sırasıyla."""
    read_bot(db, user_id, bot_id)
    with db.cursor(row_factory=class_row(Upload)) as cursor:
        return cursor.execute(
            "SELECT id, name, coalesce(failure, '') AS message, "
            "CASE WHEN failure IS NOT NULL THEN 'failed' "
            "WHEN started_at IS NOT NULL THEN 'reading' ELSE 'waiting' END AS state "
            "FROM uploads WHERE bot_id = %s ORDER BY id",
            (bot_id,),
        ).fetchall()


def remove_upload(db: psycopg.Connection, user_id: int, upload_id: int) -> None:
    """Okunmaya başlamış dosya kaldırılamaz; bitince belge olarak silinir."""
    removed = db.execute(
        "DELETE FROM uploads USING bots WHERE uploads.id = %s AND bots.id = bot_id "
        "AND manages(%s, owner_id) AND (started_at IS NULL OR failure IS NOT NULL)",
        (upload_id, user_id),
    )
    if removed.rowcount == 0:
        raise PermissionError("Bu dosya yok, senin değil ya da şu an okunuyor")


def resume_uploads(db: psycopg.Connection) -> None:
    """Açılışta: program kapanınca yarıda kalanlar yeniden sıraya girer."""
    db.execute(
        "UPDATE uploads SET started_at = NULL, "
        "failure = CASE WHEN tries >= %s THEN 'Okunurken program kapandı. Yeniden yükle.' END "
        "WHERE started_at IS NOT NULL AND failure IS NULL",
        (_TRIES,),
    )


def read_next(db: psycopg.Connection, reader: PageReader, embed: Embed) -> bool:
    """Sıradaki dosyayı kütüphaneye geçirir; sıra boşsa yanlış döner. Bağlantı `autocommit` olmalı:
    okunduğu, okuma sürerken görünür."""
    row = db.execute(
        "UPDATE uploads SET started_at = now(), tries = tries + 1 WHERE id = "
        "(SELECT id FROM uploads WHERE started_at IS NULL AND failure IS NULL "
        "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED) "
        "RETURNING id, bot_id, user_id, name, content, visibility, department"
    ).fetchone()
    if row is None:
        return False
    upload_id, bot_id, user_id, name, content, visibility, department = row
    try:
        with TemporaryDirectory() as folder:
            path = Path(folder, name)
            path.write_bytes(content)
            add_document(
                db,
                path,
                user_id,
                reader,
                embed,
                bot_id=bot_id,
                visibility=visibility,
                department=department,
            )
    except psycopg.OperationalError:
        raise
    except Exception as error:
        known = isinstance(error, ValueError | ModelUnavailable | PermissionError)
        if not known:
            _log.exception("Belge okunamadı")
        reason = str(error) if known else "Beklenmeyen bir hata oldu, dosya okunamadı."
        db.execute("UPDATE uploads SET failure = %s WHERE id = %s", (reason, upload_id))
    else:
        db.execute("DELETE FROM uploads WHERE id = %s", (upload_id,))
    return True


def keep_reading(url: str, reader: PageReader, embed: Embed) -> None:
    """Program açık kaldıkça sırayı okur. Veritabanı bağlantısı koparsa yeniden bağlanır."""
    while True:
        try:
            with psycopg.connect(url, autocommit=True) as db:
                resume_uploads(db)
                while True:
                    if not read_next(db, reader, embed):
                        time.sleep(_PAUSE)
        except psycopg.OperationalError as error:
            _log.warning("Yükleme sırasına ulaşılamadı, yeniden denenecek: %s", error)
            time.sleep(10 * _PAUSE)
