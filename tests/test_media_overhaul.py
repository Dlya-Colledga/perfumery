from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy.orm import Session


def png():
    buf = BytesIO()
    Image.new("RGBA", (24, 32), (10, 20, 30, 0)).save(buf, format="PNG")
    return buf.getvalue()


def test_upload_dedup_and_rollback(isolated_db, tmp_path):
    from app.services.media import get_url, upload

    root = tmp_path / "media"
    with Session(isolated_db) as db:
        first = upload(db, png(), "../../a.png", root=root)
        assert get_url(first).startswith("/media/")
        assert first.original_name == "a.png"
        assert upload(db, png(), "second.png", root=root).id == first.id
        with Image.open(root / first.storage_key) as img:
            assert img.format == "WEBP"
            assert img.getpixel((0, 0))[-1] == 0
        assert (root / first.thumbnail_key).is_file()
        db.rollback()
        assert not list(root.rglob("*.webp"))


def test_invalid_image(isolated_db, tmp_path):
    from app.services.media import MediaError, upload

    with Session(isolated_db) as db, pytest.raises(MediaError):
        upload(db, b"<svg>fake</svg>", "fake.png", root=tmp_path)


def test_migration_idempotent_and_reference_protection(isolated_db, tmp_path):
    from app.models import MediaAsset, ProductImage
    from app.services.media import MediaError, audit, delete_asset, references
    from scripts.migrate_media import migrate

    legacy = tmp_path / "legacy"
    legacy.mkdir()
    source = legacy / "a.png"
    source.write_bytes(png())
    root = tmp_path / "media"
    with Session(isolated_db) as db:
        photo = ProductImage(product_id=1, path="/static/images/products/a.png", alt_text="A")
        db.add(photo)
        db.commit()
        assert len(migrate(db, legacy, root)["migrated"]) == 1
        assert not root.exists()
        assert len(migrate(db, legacy, root, apply=True)["migrated"]) == 1
        db.commit()
        assert source.read_bytes() == png()
        assert not migrate(db, legacy, root, apply=True)["migrated"]
        asset = db.get(MediaAsset, photo.media_asset_id)
        assert references(db, asset.id)
        with pytest.raises(MediaError):
            delete_asset(db, asset, root=root)
        db.delete(photo)
        db.commit()
        delete_asset(db, asset, root=root)
        db.rollback()
        assert (root / asset.storage_key).is_file()
        delete_asset(db, asset, root=root)
        db.commit()
        assert not list(root.rglob("*.webp"))
        assert audit(db, root) == {"missing": [], "invalid": [], "orphan": []}


def test_path_rejects_traversal(tmp_path):
    from app.services.media import MediaError, safe_path

    with pytest.raises(MediaError):
        safe_path("../secret.webp", tmp_path)


def test_generate_preserves_existing(tmp_path):
    from scripts.generate_assets import save_webp

    path = tmp_path / "original.webp"
    path.write_bytes(b"original")
    save_webp(Image.new("RGB", (8, 8)), path)
    assert path.read_bytes() == b"original"


def test_replacing_media_preserves_references_and_commit_order(isolated_db, tmp_path):
    from app.models import MediaAsset, ProductImage
    from app.services.media import references, replace_asset, upload

    root = tmp_path / "media"
    with Session(isolated_db) as db:
        original = upload(db, png(), "first.png", root=root)
        db.add(
            ProductImage(
                product_id=1,
                media_asset_id=original.id,
                path=f"/media/{original.storage_key}",
                alt_text="Первое изображение",
            )
        )
        db.commit()
        asset_id = original.id
        old_key = original.storage_key

        next_image = BytesIO()
        Image.new("RGB", (24, 32), (200, 30, 90)).save(next_image, format="PNG")
        replace_asset(db, original, next_image.getvalue(), "second.png", root=root)
        replacement_key = original.storage_key
        assert (root / replacement_key).is_file()
        assert (root / old_key).is_file()
        db.rollback()
        assert (root / old_key).is_file()
        assert not (root / replacement_key).exists()
        original = db.get(MediaAsset, asset_id)
        assert original.storage_key == old_key

        replace_asset(db, original, next_image.getvalue(), "second.png", root=root)
        new_key = original.storage_key
        db.commit()
        assert (root / new_key).is_file()
        assert not (root / old_key).exists()
        assert references(db, original.id)
        assert original.original_name == "second.png"


def test_configured_logo_prevents_media_deletion(isolated_db, tmp_path):
    from app.services.media import MediaError, delete_asset, upload
    from app.services.site_settings import set_value

    root = tmp_path / "media"
    with Session(isolated_db) as db:
        logo = upload(db, png(), "logo.png", root=root)
        set_value(db, "ui.logo_media_id", str(logo.id))
        db.commit()
        with pytest.raises(MediaError, match="используется"):
            delete_asset(db, logo, root=root)


def test_missing_legacy_photograph_uses_local_placeholder(isolated_db):
    from app.models import Product, ProductImage

    with Session(isolated_db) as db:
        image = ProductImage(
            product_id=1,
            path="/static/images/products/original-photo-not-available.webp",
            is_primary=True,
        )
        db.add(image)
        db.commit()
        assert image.url == "/static/images/product-placeholder.svg"
        db.expire_all()
        assert db.get(Product, 1).image_url == "/static/images/product-placeholder.svg"


def test_replaced_media_updates_public_gallery_without_stale_legacy_path(browser, tmp_path):
    from app.core.database import SessionLocal
    from app.models import MediaAsset, ProductImage
    from app.services.media import get_url, replace_asset, upload

    root = tmp_path / "media"
    with SessionLocal() as db:
        first = upload(db, png(), "original.png", root=root)
        old_url = get_url(first)
        db.add(
            ProductImage(
                product_id=1,
                media_asset_id=first.id,
                path=old_url,
                alt_text="Старый снимок",
                is_primary=True,
            )
        )
        db.commit()
        asset_id = first.id

    replacement = BytesIO()
    Image.new("RGB", (24, 32), (150, 50, 90)).save(replacement, format="PNG")
    with SessionLocal() as db:
        asset = db.get(MediaAsset, asset_id)
        replace_asset(db, asset, replacement.getvalue(), "replacement.png", root=root)
        new_url = get_url(asset)
        db.commit()

    product = browser.get("/product/test-perfume")
    assert product.status_code == 200
    assert new_url in product.text
    assert old_url not in product.text
