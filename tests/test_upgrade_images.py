"""Image imports must not overwrite an administrator's catalog choices."""

import hashlib
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import MediaAsset, Product, ProductImage
from app.services.media import get_url, upload
from scripts.upgrade_images import MOCK_HASHES, apply_one


def picture(color):
    stream = BytesIO()
    Image.new("RGB", (120, 150), color).save(stream, format="WEBP")
    return stream.getvalue()


def entry(tmp_path):
    path = tmp_path / "data/catalog/images/test-perfume.webp"
    path.parent.mkdir(parents=True)
    raw = picture("blue")
    path.write_bytes(raw)
    return {
        "product_slug": "test-perfume",
        "brand": "Ателье Тест",
        "product_name": "Тестовая композиция",
        "concentration": "EDP",
        "image_path": "data/catalog/images/test-perfume.webp",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "alt_text": "Флакон",
    }


def add_photo(db, color, *, mock=False, sort_order=0):
    asset = upload(db, picture(color), "original.webp")
    if mock:
        asset.checksum = sorted(MOCK_HASHES)[0]
    photo = ProductImage(
        product_id=1,
        path=get_url(asset),
        media_asset_id=asset.id,
        sort_order=sort_order,
        is_primary=sort_order == 0,
    )
    db.add(photo)
    db.commit()
    return photo


def test_dry_run_apply_repeat_and_shared_asset(isolated_db, tmp_path):
    row = entry(tmp_path)
    with Session(isolated_db) as db:
        photo = add_photo(db, "red", mock=True)
        old_id = photo.media_asset_id
        old = db.get(MediaAsset, old_id)
        old_key, old_hash = old.storage_key, old.checksum
        assert apply_one(db, row, dry_run=True, project=tmp_path) == "WOULD_APPLY"
        db.rollback()
        assert photo.media_asset_id == old_id
        assert apply_one(db, row, project=tmp_path) == "APPLIED"
        db.commit()
        new_id = photo.media_asset_id
        assert new_id != old_id
        assert (old.storage_key, old.checksum) == (old_key, old_hash)
        assert apply_one(db, row, project=tmp_path) == "ALREADY_APPLIED"
        assert db.scalar(select(func.count()).select_from(MediaAsset)) == 2
        # Admin replaces the imported primary; next run must retain their choice.
        manual = upload(db, picture("green"), "admin.webp")
        photo.media_asset = manual
        photo.path = get_url(manual)
        db.commit()
        assert apply_one(db, row, project=tmp_path) == "PRESERVED_ADMIN_IMAGE"
        assert photo.media_asset_id == manual.id


def test_additional_admin_image_preserved(isolated_db, tmp_path):
    row = entry(tmp_path)
    with Session(isolated_db) as db:
        first = add_photo(db, "red", mock=True)
        extra = add_photo(db, "green", sort_order=1)
        before = [(p.id, p.media_asset_id, p.is_primary) for p in [first, extra]]
        assert apply_one(db, row, project=tmp_path) == "PRESERVED_ADMIN_IMAGE"
        assert [(p.id, p.media_asset_id, p.is_primary) for p in [first, extra]] == before


@pytest.mark.parametrize(
    "field,value", [("brand", "Other"), ("product_name", "Other"), ("concentration", "EDT")]
)
def test_identity_mismatch(isolated_db, tmp_path, field, value):
    row = entry(tmp_path)
    row[field] = value
    with Session(isolated_db) as db:
        assert apply_one(db, row, project=tmp_path) == "IDENTITY_MISMATCH"
        assert db.scalar(select(func.count()).select_from(MediaAsset)) == 0


def test_rollback_and_empty_product(isolated_db, tmp_path):
    row = entry(tmp_path)
    with Session(isolated_db) as db:
        assert apply_one(db, row, project=tmp_path) == "APPLIED"
        db.rollback()
        assert db.scalar(select(func.count()).select_from(MediaAsset)) == 0
        assert not list((tmp_path / "media").rglob("*.webp"))
        assert apply_one(db, row, project=tmp_path) == "APPLIED"
        db.commit()
        assert db.get(Product, 1).image_url.startswith("/media/products/")
