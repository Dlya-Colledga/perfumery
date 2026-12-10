"""Validated local image storage. The caller owns the database transaction."""

import hashlib
import os
import re
import tempfile
import warnings
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps
from sqlalchemy import event, select, update
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.models import MediaAsset, SiteSetting

MAX_BYTES = 5_000_000
MAX_PIXELS = 24_000_000
ASSET_TYPES = {
    "products",
    "brands",
    "categories",
    "banners",
    "pages",
    "collections",
    "general",
    "image",
}
KEY_PATTERN = re.compile(
    rf"(?:({'|'.join(sorted(ASSET_TYPES))})/[a-f0-9]{{32}}|thumbnails/[a-f0-9]{{32}}-thumb)\.webp"
)


class MediaError(ValueError):
    """Invalid media or operation."""


def media_root(root=None):
    return Path(root if root is not None else get_settings().media_root).resolve()


def safe_path(key, root=None):
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise MediaError("Недопустимый ключ файла")
    base = media_root(root)
    path = base / key
    if path.is_symlink() or path.parent.is_symlink() or not path.resolve().is_relative_to(base):
        raise MediaError("Недопустимый путь файла")
    return path


def get_url(asset, thumbnail=False):
    key = (asset.thumbnail_key or asset.storage_key) if thumbnail else asset.storage_key
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise MediaError("Недопустимый ключ файла")
    return f"{get_settings().media_url.rstrip('/')}/{key}"


def _decode(raw):
    if not raw or len(raw) > MAX_BYTES:
        raise MediaError("Размер изображения должен быть до 5 МБ")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as source:
                if source.format not in {"JPEG", "PNG", "WEBP"}:
                    raise MediaError("Допустимы JPEG, PNG и WebP")
                if source.width * source.height > MAX_PIXELS:
                    raise MediaError("Слишком большое изображение")
                if getattr(source, "n_frames", 1) != 1:
                    raise MediaError("Анимированные изображения не поддерживаются")
                source.verify()
            with Image.open(BytesIO(raw)) as source:
                picture = ImageOps.exif_transpose(source)
                picture.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                mode = (
                    "RGBA" if "A" in picture.getbands() or "transparency" in picture.info else "RGB"
                )
                picture = picture.convert(mode)
                picture.info.clear()
                return picture
    except MediaError:
        raise
    except (
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise MediaError("Некорректное или слишком большое изображение") from exc


def _write(picture, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".upload-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            picture.save(handle, format="WEBP", quality=86, method=4)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def _remove(paths):
    for path in paths:
        path.unlink(missing_ok=True)


@event.listens_for(Session, "after_commit")
def _committed(db):
    if db.in_nested_transaction():
        return
    db.info.pop("media_created", None)
    _remove(db.info.pop("media_deleted", []))


@event.listens_for(Session, "after_transaction_end")
def _ended(db, transaction):
    if transaction.parent is None:
        _remove(db.info.pop("media_created", []))
        db.info.pop("media_deleted", None)


def _lock_media(db):
    # SQLite serializes writers before checking references/checksum.
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(MediaAsset).where(MediaAsset.id == -1).values(id=-1))


def upload(db, raw, original_name, *, asset_type="products", alt_text="", user_id=None, root=None):
    """Validate, normalize and flush one image; rollback removes new files."""
    if asset_type not in ASSET_TYPES:
        raise MediaError("Неизвестный тип медиа")
    if db.in_nested_transaction():
        raise MediaError("Загрузка внутри вложенной транзакции не поддерживается")
    picture = _decode(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    _lock_media(db)
    existing = db.scalar(select(MediaAsset).where(MediaAsset.checksum == checksum))
    if existing:
        if not all(
            safe_path(key, root).is_file() for key in (existing.storage_key, existing.thumbnail_key)
        ):
            raise MediaError("Файлы существующего изображения отсутствуют")
        return existing
    key = uuid4().hex
    storage = safe_path(f"{asset_type}/{key}.webp", root)
    thumbnail = safe_path(f"thumbnails/{key}-thumb.webp", root)
    paths = [storage, thumbnail]
    try:
        _write(picture, storage)
        preview = picture.copy()
        preview.thumbnail((320, 320), Image.Resampling.LANCZOS)
        _write(preview, thumbnail)
        db.info.setdefault("media_created", []).extend(paths)
        asset = MediaAsset(
            storage_key=storage.relative_to(media_root(root)).as_posix(),
            thumbnail_key=thumbnail.relative_to(media_root(root)).as_posix(),
            original_name=original_name.replace("\\", "/").split("/")[-1][:255] or "image",
            mime_type="image/webp",
            size_bytes=storage.stat().st_size,
            width=picture.width,
            height=picture.height,
            checksum=checksum,
            alt_text=alt_text.strip()[:255],
            asset_type=asset_type,
            uploaded_by=user_id,
        )
        db.add(asset)
        db.flush()
        return asset
    except Exception:
        _remove(paths)
        raise


upload_bytes = upload


def replace_asset(db, asset, raw, original_name, *, root=None):
    """Safely replace the content of a registered asset without breaking its references.

    New files are prepared before updating the SQL row. Existing image files
    remain valid until the transaction commits. A rollback removes the new
    files and retains the previous keys and content.
    """
    if db.in_nested_transaction():
        raise MediaError("Замена внутри вложенной транзакции не поддерживается")
    picture = _decode(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    _lock_media(db)
    duplicate = db.scalar(
        select(MediaAsset.id).where(MediaAsset.checksum == checksum, MediaAsset.id != asset.id)
    )
    if duplicate is not None:
        raise MediaError("Это изображение уже есть в медиатеке; выберите существующий файл")
    key = uuid4().hex
    storage = safe_path(f"{asset.asset_type}/{key}.webp", root)
    thumbnail = safe_path(f"thumbnails/{key}-thumb.webp", root)
    new_paths = [storage, thumbnail]
    old_paths = [
        safe_path(previous, root)
        for previous in (asset.storage_key, asset.thumbnail_key)
        if previous
    ]
    try:
        _write(picture, storage)
        preview = picture.copy()
        preview.thumbnail((320, 320), Image.Resampling.LANCZOS)
        _write(preview, thumbnail)
        db.info.setdefault("media_created", []).extend(new_paths)
        asset.storage_key = storage.relative_to(media_root(root)).as_posix()
        asset.thumbnail_key = thumbnail.relative_to(media_root(root)).as_posix()
        asset.original_name = original_name.replace("\\", "/").split("/")[-1][:255] or "image"
        asset.mime_type = "image/webp"
        asset.size_bytes = storage.stat().st_size
        asset.width = picture.width
        asset.height = picture.height
        asset.checksum = checksum
        db.flush()
        db.info.setdefault("media_deleted", []).extend(old_paths)
        return asset
    except Exception:
        _remove(new_paths)
        raise


def references(db, asset_id):
    """Use actual FK metadata so all CMS and product references are covered."""
    db.flush()
    found = []
    for table in MediaAsset.metadata.tables.values():
        for column in table.columns:
            if any(fk.column.table is MediaAsset.__table__ for fk in column.foreign_keys):
                rows = db.execute(select(table.c.id).where(column == asset_id)).scalars().all()
                found.extend({"table": table.name, "id": row, "field": column.name} for row in rows)
    logo = db.get(SiteSetting, "ui.logo_media_id")
    if logo and logo.value == str(asset_id):
        found.append({"table": "site_settings", "id": logo.key, "field": "value"})
    return found


def delete_asset(db, asset, root=None):
    if db.in_nested_transaction():
        raise MediaError("Удаление внутри вложенной транзакции не поддерживается")
    _lock_media(db)
    if references(db, asset.id):
        raise MediaError("Изображение используется")
    paths = [safe_path(key, root) for key in (asset.storage_key, asset.thumbnail_key) if key]
    db.delete(asset)
    db.flush()
    db.info.setdefault("media_deleted", []).extend(paths)


def audit(db, root=None):
    base = media_root(root)
    expected = set()
    missing = []
    invalid = []
    for asset in db.scalars(select(MediaAsset)):
        for key in (asset.storage_key, asset.thumbnail_key):
            if key is None:
                continue
            try:
                path = safe_path(key, base)
            except MediaError:
                invalid.append(key)
                continue
            expected.add(key)
            if not path.is_file():
                missing.append(key)
    orphan = sorted(
        p.relative_to(base).as_posix()
        for p in base.glob("*/*.webp")
        if p.is_file()
        and not p.is_symlink()
        and not p.parent.is_symlink()
        and KEY_PATTERN.fullmatch(p.relative_to(base).as_posix())
        and p.relative_to(base).as_posix() not in expected
    )
    return {"missing": sorted(missing), "invalid": sorted(invalid), "orphan": orphan}
