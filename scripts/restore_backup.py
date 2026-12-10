"""Offline, verified restore of an ÉLIXIR backup.

Run only after stopping the web server and database writers. This CLI creates
an additional backup before changing the live database or media directory.
"""

import argparse
import os
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4

from app.core.settings import get_settings
from app.services.backups import BackupError, create_backup, verify_backup


def restore(
    archive: Path,
    *,
    database: Path,
    media_root: Path,
    backup_root: Path,
    confirmed: bool = False,
    server_stopped: bool = False,
) -> dict:
    if not confirmed or not server_stopped:
        raise BackupError("Остановите сервер и подтвердите операцию --confirm --server-stopped")
    archive = archive.resolve()
    database = database.resolve()
    media_root = media_root.resolve()
    backup_root = backup_root.resolve()
    if not database.is_file():
        raise BackupError("Исходная БД отсутствует: безопасный откат невозможен")
    if (
        media_root == database
        or database.is_relative_to(media_root)
        or backup_root.is_relative_to(media_root)
        or media_root.is_relative_to(backup_root)
    ):
        raise BackupError("Некорректное расположение БД и медиакаталогов")
    details = verify_backup(archive)
    maintenance = media_root.parent / ".maintenance"
    if maintenance.exists():
        raise BackupError("Магазин уже находится в режиме обслуживания")
    backup_root.mkdir(parents=True, exist_ok=True)
    database.parent.mkdir(parents=True, exist_ok=True)
    media_root.parent.mkdir(parents=True, exist_ok=True)
    backup = create_backup(root=backup_root, database=database, media_root=media_root)
    suffix = uuid4().hex
    previous_media = media_root.with_name(f".media-before-restore-{suffix}")
    try:
        maintenance.write_text("Восстановление резервной копии\n", encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix=".restore-", dir=database.parent) as work:
            staging = Path(work)
            staged_db = staging / "restored.sqlite3"
            staged_media = staging / "media"
            staged_media.mkdir()
            old_db = staging / "old.sqlite3"
            with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as src:
                with sqlite3.connect(old_db) as dst:
                    src.backup(dst)
            with zipfile.ZipFile(archive) as source:
                with source.open("database.sqlite3") as payload, staged_db.open("wb") as output:
                    shutil.copyfileobj(payload, output)
                manifest = __import__("json").loads(source.read("manifest.json"))
                for item in manifest["media"]:
                    key = item["key"]
                    target = (staged_media / key).resolve()
                    if not target.is_relative_to(staged_media):
                        raise BackupError("Недопустимый путь изображения")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with source.open(f"media/{key}") as payload, target.open("wb") as output:
                        shutil.copyfileobj(payload, output)
            with sqlite3.connect(f"file:{staged_db}?mode=ro", uri=True) as restored:
                if restored.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise BackupError("Некорректная SQLite-база")
                if restored.execute("PRAGMA foreign_key_check").fetchall():
                    raise BackupError("Нарушена ссылочная целостность резервной копии")
            if media_root.exists():
                os.replace(media_root, previous_media)
            try:
                os.replace(staged_media, media_root)
                os.replace(staged_db, database)
            except Exception:
                if previous_media.exists():
                    if media_root.exists():
                        shutil.rmtree(media_root)
                    os.replace(previous_media, media_root)
                shutil.copy2(old_db, database)
                raise
        if previous_media.exists():
            shutil.rmtree(previous_media)
    finally:
        maintenance.unlink(missing_ok=True)
    return {"restored": details, "previous_backup": backup["name"]}


def main() -> None:
    settings = get_settings()
    from sqlalchemy.engine import make_url

    db_name = make_url(settings.database_url).database
    if not db_name or db_name == ":memory:":
        raise SystemExit("Требуется файловая база SQLite")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Путь к ZIP резервной копии")
    parser.add_argument("--database", type=Path, default=Path(db_name))
    parser.add_argument("--media-root", type=Path, default=settings.media_root)
    parser.add_argument("--backup-root", type=Path, default=settings.backup_root)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--server-stopped", action="store_true")
    args = parser.parse_args()
    try:
        result = restore(
            args.archive,
            database=args.database,
            media_root=args.media_root,
            backup_root=args.backup_root,
            confirmed=args.confirm,
            server_stopped=args.server_stopped,
        )
    except BackupError as exc:
        parser.error(str(exc))
    else:
        print(f"Восстановлено: {result['restored']['name']}")
        print(f"Предыдущие данные сохранены: {result['previous_backup']}")


if __name__ == "__main__":
    main()
