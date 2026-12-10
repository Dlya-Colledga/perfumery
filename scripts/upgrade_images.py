"""Apply verified catalog photographs without replacing administrator photographs.

Run from the repository root with the application's DATABASE_URL and MEDIA_ROOT:
    uv run python -m scripts.upgrade_images --dry-run
    uv run python -m scripts.upgrade_images [--slug PRODUCT_SLUG]
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.database import make_engine
from app.core.settings import get_settings
from app.models import PRODUCT_PLACEHOLDER_URL, Product, ProductImage
from app.services.media import get_url, safe_path, upload

PROJECT = Path(__file__).resolve().parents[1]
MANIFEST = PROJECT / "data/catalog/image_manifest.json"
MOCK_NAME = "Без названия326_20261208225424.png"
MOCK_HASHES = {
    "46b6e4ac81203ce7a08b2118d30fa20cc9f5f1523518d82ef521db7705d482e4",
    "2467838a69c4c550cb32ca541885c88e3c316230fc39e7091bffbdf346757916",
}
REQUIRED = {
    "product_slug",
    "brand",
    "product_name",
    "concentration",
    "image_path",
    "source_page_url",
    "source_image_url",
    "source_name",
    "license_or_usage_notes",
    "sha256",
    "width",
    "height",
    "alt_text",
    "verified_at",
}


class UpgradeError(ValueError):
    """Invalid manifest, image or database schema."""


def load_manifest(path=MANIFEST, project=PROJECT):
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise UpgradeError("Manifest must be a JSON array")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not REQUIRED <= row.keys():
            raise UpgradeError("Missing required manifest fields")
        slug = row["product_slug"]
        if not isinstance(slug, str) or slug in seen:
            raise UpgradeError(f"Invalid/duplicate slug: {slug}")
        seen.add(slug)
        for key in REQUIRED - {"width", "height"}:
            if not isinstance(row[key], str) or not row[key].strip():
                raise UpgradeError(f"Empty/invalid {key}: {slug}")
        if row["image_path"] != f"data/catalog/images/{slug}.webp":
            raise UpgradeError(f"Unexpected image path: {slug}")
        source = (project / row["image_path"]).resolve()
        if not source.is_relative_to((project / "data/catalog/images").resolve()):
            raise UpgradeError(f"Image escapes catalog directory: {slug}")
        for key in ("source_page_url", "source_image_url"):
            url = urlparse(row[key])
            if url.scheme != "https" or not url.netloc:
                raise UpgradeError(f"Invalid source URL: {slug}")
        if hashlib.sha256(source.read_bytes()).hexdigest() != row["sha256"]:
            raise UpgradeError(f"Checksum mismatch: {slug}")
        with Image.open(source) as image:
            if image.format != "WEBP" or image.size != (row["width"], row["height"]):
                raise UpgradeError(f"Wrong image format/dimensions: {slug}")
            image.verify()
    return rows


def is_placeholder(photo, root=None):
    """Use content identity; IDs and original names alone are not trustworthy."""
    if photo is None:
        return True
    asset = photo.media_asset
    if asset:
        if asset.checksum in MOCK_HASHES:
            return True
        path = safe_path(asset.storage_key, root)
        return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() in MOCK_HASHES
    return photo.path in {"", PRODUCT_PLACEHOLDER_URL}


def apply_one(db, row, *, dry_run=False, project=PROJECT, root=None):
    """Caller owns one non-nested transaction. Preserve all other image rows."""
    product = db.scalar(select(Product).where(Product.slug == row["product_slug"]))
    if product is None:
        return "MISSING_PRODUCT"
    if (product.brand.name, product.name, product.concentration) != (
        row["brand"],
        row["product_name"],
        row["concentration"],
    ):
        return "IDENTITY_MISMATCH"
    primary = next((p for p in product.images if p.is_primary), None)
    primary = primary or next(iter(product.images), None)
    if primary and primary.media_asset and primary.media_asset.checksum == row["sha256"]:
        asset = primary.media_asset
        if not all(
            key and safe_path(key, root).is_file()
            for key in (asset.storage_key, asset.thumbnail_key)
        ):
            return "MISSING_IMPORTED_FILE"
        return "ALREADY_APPLIED"
    if not is_placeholder(primary, root):
        return "PRESERVED_ADMIN_IMAGE"
    # An additional real image may be an administrator's pending choice. Do not touch it.
    if any(not is_placeholder(p, root) for p in product.images):
        return "PRESERVED_ADMIN_IMAGE"
    if dry_run:
        return "WOULD_APPLY"
    path = project / row["image_path"]
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != row["sha256"]:
        raise UpgradeError(f"Image changed after preflight: {product.slug}")
    asset = upload(db, raw, path.name, alt_text=row["alt_text"], root=root)
    if primary is None:
        primary = ProductImage(product_id=product.id, sort_order=0)
        db.add(primary)
    primary.media_asset_id = asset.id
    primary.media_asset = asset
    primary.path = get_url(asset)
    primary.alt_text = row["alt_text"]
    primary.is_primary = True
    db.flush()
    return "APPLIED"


def run(*, dry_run=False, slug=None, manifest=MANIFEST):
    rows = load_manifest(manifest)
    if slug:
        rows = [r for r in rows if r["product_slug"] == slug]
        if not rows:
            raise UpgradeError(f"No published image in manifest for slug: {slug}")
    settings = get_settings()
    url = make_url(settings.database_url)
    if url.get_backend_name() == "sqlite" and (
        not url.database or url.database == ":memory:" or not Path(url.database).is_file()
    ):
        raise UpgradeError("Configured SQLite database does not exist; no database was created")
    engine = make_engine(settings.database_url)
    report = []
    try:
        schema = inspect(engine)
        if not schema.has_table("media_assets") or "media_asset_id" not in {
            c["name"] for c in schema.get_columns("product_images")
        }:
            raise UpgradeError(
                "Configured database has an old schema. Check DATABASE_URL and run Alembic first."
            )
        for row in rows:
            with Session(engine) as db:
                try:
                    # Serialize with admin writes before reading image identity on SQLite.
                    if engine.dialect.name == "sqlite" and not dry_run:
                        db.execute(text("BEGIN IMMEDIATE"))
                    status = apply_one(db, row, dry_run=dry_run)
                    if status == "APPLIED":
                        db.commit()
                    else:
                        db.rollback()
                    report.append({"slug": row["product_slug"], "status": status})
                except Exception as exc:
                    db.rollback()
                    report.append(
                        {"slug": row["product_slug"], "status": "ERROR", "error": str(exc)}
                    )
    finally:
        engine.dispose()
    return {
        "dry_run": dry_run,
        "totals": dict(Counter(r["status"] for r in report)),
        "products": report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Validate without writing DB or media")
    mode.add_argument("--apply", action="store_true", help="Apply (also the default)")
    parser.add_argument("--slug", help="Process one published product image")
    args = parser.parse_args()
    try:
        report = run(dry_run=args.dry_run, slug=args.slug)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Image upgrade stopped: {exc}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    failed = {"ERROR", "MISSING_PRODUCT", "IDENTITY_MISMATCH", "MISSING_IMPORTED_FILE"}
    return int(bool(failed.intersection(report["totals"])))


if __name__ == "__main__":
    raise SystemExit(main())
