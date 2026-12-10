"""Private, verifiable SQLite + media snapshots.

SQLite's online Backup API copies a transactionally coherent database
including WAL state. Files are selected from the backup database, and every
copied byte is hashed before the archive is published.
"""

import hashlib
import json
import os
import sqlite3
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy.engine import make_url

from app.core.settings import get_settings
from app.services.media import MediaError, safe_path

MANIFEST_NAME = "manifest.json"
DATABASE_NAME = "database.sqlite3"
BACKUP_VERSION = 1
MAX_FILE_BYTES = 100 * 1024 * 1024


class BackupError(ValueError):
    pass


def _database_path() -> Path:
    parsed = make_url(get_settings().database_url)
    if parsed.get_backend_name() != "sqlite" or parsed.database in {None, ":memory:"}:
        raise BackupError("Резервные копии требуют локального файла SQLite")
    return Path(parsed.database).resolve()


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _ensure_private_backup_dir(root: Path | None = None) -> Path:
    target = Path(root or get_settings().backup_root).resolve()
    media = get_settings().media_root.resolve()
    if target.is_relative_to(media) or media.is_relative_to(target):
        raise BackupError("Каталог резервных копий должен быть вне медиа")
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(target, 0o700)
    return target


def _name_ok(name: str) -> bool:
    return (
        len(name) <= 100
        and name.startswith("elixir-")
        and name.endswith(".zip")
        and name.removesuffix(".zip")
        .removeprefix("elixir-")
        .replace("-", "")
        .replace("_", "")
        .isalnum()
    )


def backup_path(name: str, root: Path | None = None) -> Path:
    if not _name_ok(name):
        raise BackupError("Некорректное имя резервной копии")
    base = _ensure_private_backup_dir(root)
    target = base / name
    if target.is_symlink() or not target.resolve().is_relative_to(base):
        raise BackupError("Недопустимый путь к копии")
    return target


def _dump_sqlite(source: Path, destination: Path) -> None:
    if not source.is_file():
        raise BackupError("Файл рабочей SQLite-базы отсутствует")
    with sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30) as src:
        with sqlite3.connect(destination, timeout=30) as dst:
            src.backup(dst, pages=100, sleep=0.02)
            integrity = dst.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise BackupError(f"SQLite integrity_check: {integrity}")


def create_backup(
    *, root: Path | None = None, database: Path | None = None, media_root: Path | None = None
) -> dict:
    """Publish a complete backup with an atomic rename, or leave none."""
    destination_root = _ensure_private_backup_dir(root)
    source_db = Path(database or _database_path()).resolve()
    source_media = Path(media_root or get_settings().media_root).resolve()
    identifier = datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:12]
    final = backup_path(f"elixir-{identifier}.zip", destination_root)
    with tempfile.TemporaryDirectory(prefix=".backup-", dir=destination_root) as temp_dir:
        temp = Path(temp_dir)
        database_copy = temp / DATABASE_NAME
        _dump_sqlite(source_db, database_copy)
        with sqlite3.connect(f"file:{database_copy}?mode=ro", uri=True) as db:
            version_row = db.execute("SELECT version_num FROM alembic_version").fetchone()
            if not version_row:
                raise BackupError("Отсутствует версия схемы Alembic")
            entries = db.execute(
                "SELECT storage_key, thumbnail_key FROM media_assets ORDER BY id"
            ).fetchall()
        keys = sorted({key for pair in entries for key in pair if key})
        manifest = {
            "format": BACKUP_VERSION,
            "created_at": datetime.now(UTC).isoformat(),
            "schema_revision": version_row[0],
            "database": {
                "filename": DATABASE_NAME,
                "sha256": _digest(database_copy.read_bytes()),
                "size": database_copy.stat().st_size,
            },
            "media": [],
        }
        tmp_archive = temp / "snapshot.zip"
        with zipfile.ZipFile(tmp_archive, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(database_copy, DATABASE_NAME)
            for key in keys:
                try:
                    image_path = safe_path(key, source_media)
                except MediaError as exc:
                    raise BackupError(f"Некорректный ключ изображения: {key}") from exc
                if not image_path.is_file() or image_path.stat().st_size > MAX_FILE_BYTES:
                    raise BackupError(f"Отсутствует или слишком велик файл: {key}")
                data = image_path.read_bytes()
                manifest["media"].append({"key": key, "sha256": _digest(data), "size": len(data)})
                archive.writestr(f"media/{key}", data)
            archive.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))
        verify_backup(tmp_archive)
        with open(tmp_archive, "rb") as src, open(temp / "ready.zip", "wb") as dest:
            while block := src.read(1024 * 1024):
                dest.write(block)
            dest.flush()
            os.fsync(dest.fileno())
        os.replace(temp / "ready.zip", final)
    os.chmod(final, 0o600)
    return {
        "name": final.name,
        "size": final.stat().st_size,
        "created_at": manifest["created_at"],
        "schema_revision": manifest["schema_revision"],
        "files": len(keys),
    }


def verify_backup(archive_path: str | Path) -> dict:
    """Reject modified, truncated or path-traversal archives before use."""
    path = Path(archive_path)
    if not path.is_file() or path.stat().st_size > 4 * 1024 * 1024 * 1024:
        raise BackupError("Резервная копия отсутствует или превышает лимит")
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            members = {info.filename for info in infos}
            if len(infos) != len(members) or MANIFEST_NAME not in members:
                raise BackupError("Повреждённый манифест копии")
            manifest = json.loads(archive.read(MANIFEST_NAME))
            if not isinstance(manifest, dict) or manifest.get("format") != BACKUP_VERSION:
                raise BackupError("Неподдерживаемый формат копии")
            db_info = manifest.get("database")
            if not isinstance(db_info, dict) or db_info.get("filename") != DATABASE_NAME:
                raise BackupError("Некорректный снимок базы данных")
            media_items = manifest.get("media")
            if not isinstance(media_items, list):
                raise BackupError("Некорректный список изображений")
            required = {MANIFEST_NAME, DATABASE_NAME}
            for info in media_items:
                if not isinstance(info, dict) or "filename" in info:
                    raise BackupError("Некорректная запись изображения")
                key = info.get("key")
                if not isinstance(key, str) or f"media/{key}" in required:
                    raise BackupError("Некорректный или повторяющийся ключ изображения")
                safe_path(key)
                required.add(f"media/{key}")
            if members != required:
                raise BackupError("В резервной копии содержатся посторонние файлы")
            for item in [db_info, *media_items]:
                item_path = item.get("filename") or f"media/{item['key']}"
                entry = archive.getinfo(item_path)
                if (
                    entry.file_size < 0
                    or entry.file_size
                    > max(
                        MAX_FILE_BYTES, 2 * 1024 * 1024 * 1024 if item_path == DATABASE_NAME else 0
                    )
                    or type(item.get("size")) is not int
                    or entry.file_size != item.get("size")
                ):
                    raise BackupError(f"Недопустимый размер файла в копии: {item_path}")
                with archive.open(item_path) as stream:
                    digest = hashlib.sha256()
                    while block := stream.read(1024 * 1024):
                        digest.update(block)
                if digest.hexdigest() != item.get("sha256"):
                    raise BackupError(f"Не совпала контрольная сумма: {item_path}")
            return {
                "name": path.name,
                "created_at": manifest.get("created_at", ""),
                "schema_revision": manifest.get("schema_revision", ""),
                "files": len(media_items),
                "size": path.stat().st_size,
            }
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        if isinstance(exc, BackupError):
            raise
        raise BackupError(f"Не удалось проверить резервную копию: {exc}") from exc


def list_backups(*, root: Path | None = None) -> list[dict]:
    entries = []
    for path in sorted(_ensure_private_backup_dir(root).glob("elixir-*.zip"), reverse=True):
        if not _name_ok(path.name) or path.is_symlink():
            continue
        try:
            details = verify_backup(path)
            details["valid"] = True
        except BackupError:
            details = {
                "name": path.name,
                "size": path.stat().st_size,
                "created_at": datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(),
                "valid": False,
            }
        entries.append(details)
    return entries


def delete_backup(name: str, *, root: Path | None = None) -> None:
    path = backup_path(name, root)
    if not path.is_file():
        raise BackupError("Резервная копия не найдена")
    path.unlink()
