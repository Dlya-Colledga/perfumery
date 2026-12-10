"""Explicit migration and audit for legacy catalog photos. Dry run by default."""

import argparse
import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import make_engine
from app.core.settings import get_settings
from app.models import MediaAsset, ProductImage
from app.services.media import MAX_BYTES, MediaError, _decode, audit, get_url, upload

PREFIX = "/static/images/products/"
LEGACY_ROOT = Path(__file__).resolve().parents[1] / "app/static/images/products"


def migrate(db, legacy_root, media_root, *, apply=False):
    report = {"migrated": [], "skipped": [], "errors": []}
    legacy_root = Path(legacy_root).resolve()
    for photo in db.scalars(select(ProductImage).order_by(ProductImage.id)):
        if photo.media_asset_id or not photo.path.startswith(PREFIX):
            report["skipped"].append(photo.id)
            continue
        name = photo.path.removeprefix(PREFIX)
        path = legacy_root / name
        try:
            if not name or Path(name).name != name or path.is_symlink():
                raise MediaError("Недопустимый путь")
            with path.open("rb") as handle:
                raw = handle.read(MAX_BYTES + 1)
            _decode(raw)
        except (OSError, MediaError) as exc:
            report["errors"].append({"id": photo.id, "path": photo.path, "error": str(exc)})
            continue
        entry = {"id": photo.id, "path": photo.path, "sha256": hashlib.sha256(raw).hexdigest()}
        if apply:
            try:
                asset = upload(db, raw, name, alt_text=photo.alt_text, root=media_root)
            except (OSError, MediaError) as exc:
                report["errors"].append({"id": photo.id, "path": photo.path, "error": str(exc)})
                break
            photo.media_asset_id = asset.id
            entry["media_url"] = get_url(asset)
        report["migrated"].append(entry)
    return report


def audit_inventory(db, root):
    """Include unexpected filesystem entries without reading or deleting them."""
    base = Path(root).resolve()
    report = audit(db, base)
    registered = {
        key
        for pair in db.execute(select(MediaAsset.storage_key, MediaAsset.thumbnail_key))
        for key in pair
        if key
    }
    known = registered | set(report["orphan"])
    report["unknown"] = sorted(
        path.relative_to(base).as_posix()
        for path in base.rglob("*")
        if (path.is_symlink() or path.is_file()) and path.relative_to(base).as_posix() not in known
    )
    return report


def backup_database(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src:
        with sqlite3.connect(destination) as dst:
            src.backup(dst)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True, help="Existing SQLite database")
    parser.add_argument("--media-root", type=Path, default=get_settings().media_root)
    parser.add_argument("--legacy-root", type=Path, default=LEGACY_ROOT)
    parser.add_argument("--backup-root", type=Path, default=get_settings().backup_root)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--audit", action="store_true", help="Report missing/orphan media files")
    args = parser.parse_args()
    database = args.database.resolve()
    if not database.is_file():
        parser.error("Database must already exist and be migrated to head")
    if args.audit and args.apply:
        parser.error("--audit is read-only")
    engine = make_engine(f"sqlite:///{database}")
    backup = None
    with Session(engine) as db:
        if args.audit:
            report = audit_inventory(db, args.media_root)
        else:
            report = migrate(db, args.legacy_root, args.media_root)
            if args.apply and not report["errors"]:
                stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
                backup = args.backup_root / f"{database.stem}-media-{stamp}.db"
                backup_database(database, backup)
                report = migrate(db, args.legacy_root, args.media_root, apply=True)
                if report["errors"]:
                    db.rollback()
                    for entry in report["migrated"]:
                        entry.pop("media_url", None)
                else:
                    db.commit()
    engine.dispose()
    report["applied"] = bool(args.apply and backup and not report.get("errors"))
    if backup:
        report["backup"] = str(backup)
    result = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        args.report.write_text(result + "\n", encoding="utf-8")
    print(result)
    if report.get("errors") or report.get("missing") or report.get("invalid"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
