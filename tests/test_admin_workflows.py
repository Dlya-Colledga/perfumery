"""Seller tasks exercised over HTTP against disposable Alembic databases."""

from io import BytesIO

from PIL import Image
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.settings import get_settings
from app.models import (
    AuditLog,
    MediaAsset,
    Product,
    ProductImage,
    ProductVariant,
    StockMovement,
    User,
)
from app.services.backups import BackupError, create_backup, verify_backup
from app.services.site_settings import get_delivery_fee
from tests.test_store_http import login, token


def _image_data(color=(20, 30, 50)):
    image = BytesIO()
    Image.new("RGB", (64, 64), color).save(image, format="PNG")
    return image.getvalue()


def _product_form(**updates):
    data = {
        "name": "Аромат проверяемый",
        "slug": "aromat-proveryaemyi",
        "brand_id": "1",
        "category_id": "1",
        "family_id": "1",
        "description": "Полноценный аромат для проверки работы карточки",
        "concentration": "EDP",
        "gender": "unisex",
        "season": "all",
        "occasion": "daily",
        "intensity": "3",
        "status": "draft",
    }
    data.update(updates)
    return data


def test_admin_all_workflow_pages_render(browser):
    login(browser, "admin@example.com", "Admin-Strong-2026")
    paths = [
        "/admin/products",
        "/admin/products/new",
        "/admin/products/1/edit",
        "/admin/inventory",
        "/admin/inventory/1",
        "/admin/orders",
        "/admin/customers",
        "/admin/customers/1",
        "/admin/reviews",
        "/admin/media",
        "/admin/content",
        "/admin/banners",
        "/admin/collections",
        "/admin/pages",
        "/admin/settings",
        "/admin/settings?section=delivery",
        "/admin/staff",
        "/admin/audit",
        "/admin/backups",
    ]
    for path in paths:
        response = browser.get(path, follow_redirects=False)
        assert response.status_code == 200, f"{path}: {response.status_code}: {response.text[:300]}"
        assert "ÉLIXIR" in response.text, path


def test_product_full_editor_primary_and_stock(browser, tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path / "media"))
    get_settings.cache_clear()
    login(browser, "admin@example.com", "Admin-Strong-2026")
    csrf = token(browser, "/admin/products/new")
    created = browser.post(
        "/admin/products/new",
        data={
            "csrf_token": csrf,
            **_product_form(
                sku="EDITOR-050", volume_ml="50", price_som="1250.55", stock="3", is_active="on"
            ),
        },
        follow_redirects=False,
    )
    assert created.status_code == 303, created.text[:500]
    with SessionLocal() as db:
        product = db.scalar(select(Product).where(Product.slug == "aromat-proveryaemyi"))
        assert product is not None
        product_id = product.id
        assert product.status == "draft"
        assert product.is_active is False
        assert len(product.variants) == 1
        assert product.variants[0].price_tyiyn == 125055
        assert product.variants[0].stock == 3
        assert db.scalar(
            select(StockMovement).where(StockMovement.variant_id == product.variants[0].id)
        )

    upload = browser.post(
        f"/admin/products/{product_id}/images/upload",
        data={"csrf_token": csrf},
        files=[
            ("photos", ("one.png", _image_data(), "image/png")),
            ("photos", ("two.png", _image_data((40, 60, 80)), "image/png")),
        ],
        follow_redirects=False,
    )
    assert upload.status_code == 303, upload.text[:500]
    with SessionLocal() as db:
        photo_rows = db.scalars(
            select(ProductImage)
            .where(ProductImage.product_id == product_id)
            .order_by(ProductImage.sort_order)
        ).all()
        assert len(photo_rows) == 2
        assert sum(p.is_primary for p in photo_rows) == 1
        first_id, second_id = [p.id for p in photo_rows]
        assert all(p.media_asset_id for p in photo_rows)
        assert len(db.scalars(select(MediaAsset)).all()) == 2

    primary = browser.post(
        f"/admin/products/{product_id}/images/{second_id}/primary",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert primary.status_code == 303
    move = browser.post(
        f"/admin/products/{product_id}/images/{second_id}/move",
        data={"csrf_token": csrf, "direction": "up"},
        follow_redirects=False,
    )
    assert move.status_code == 303
    with SessionLocal() as db:
        photos = db.scalars(
            select(ProductImage)
            .where(ProductImage.product_id == product_id)
            .order_by(ProductImage.sort_order)
        ).all()
        assert photos[0].id == second_id
        assert photos[0].is_primary
        assert not photos[1].is_primary
    published = browser.post(
        f"/admin/products/{product_id}/edit",
        data={"csrf_token": csrf, **_product_form(status="published")},
        follow_redirects=False,
    )
    assert published.status_code == 303, published.text[:500]
    with SessionLocal() as db:
        item = db.get(Product, product_id)
        assert item.is_active and item.status == "published"
        assert item.image_url.startswith("/media/products/")
        assert db.scalar(select(AuditLog).where(AuditLog.entity_id == str(product_id)))
    response = browser.get("/product/aromat-proveryaemyi")
    assert response.status_code == 200
    assert "/media/products/" in response.text
    removed = browser.post(
        f"/admin/products/{product_id}/images/{second_id}/remove",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert removed.status_code == 303
    with SessionLocal() as db:
        photos = db.scalars(select(ProductImage).where(ProductImage.product_id == product_id)).all()
        assert len(photos) == 1 and photos[0].id == first_id and photos[0].is_primary


def test_inventory_settings_and_role_checks(browser):
    login(browser, "admin@example.com", "Admin-Strong-2026")
    csrf = token(browser, "/admin/settings")
    settings = browser.post(
        "/admin/settings/delivery",
        data={
            "csrf_token": csrf,
            "delivery.courier_enabled": "on",
            "delivery.pickup_enabled": "on",
            "delivery.courier_fee_tyiyn": "350.75",
            "delivery.free_threshold_tyiyn": "5000",
            "delivery.pickup_address": "Тестовый адрес",
        },
        follow_redirects=False,
    )
    assert settings.status_code == 303, settings.text[:300]
    with SessionLocal() as db:
        assert get_delivery_fee(db, "courier", 100_000) == 35075
        assert get_delivery_fee(db, "courier", 500_000) == 0
    update = browser.post(
        "/admin/inventory/1/adjust",
        data={
            "csrf_token": csrf,
            "operation": "receipt",
            "amount": "7",
            "reason": "Тестовая поставка",
        },
        follow_redirects=False,
    )
    assert update.status_code == 303
    with SessionLocal() as db:
        assert db.get(ProductVariant, 1).stock == 9
        movement = db.scalar(select(StockMovement).where(StockMovement.variant_id == 1))
        assert (movement.quantity_delta, movement.stock_before, movement.stock_after) == (7, 2, 9)
        staff = db.get(User, 2)
        staff.admin_role = "order_manager"
        db.commit()
    assert browser.get("/admin/products").status_code == 403
    assert browser.get("/admin/orders").status_code == 200
    assert browser.get("/admin/staff").status_code == 403


def test_owner_last_role_and_customer_sessions(browser):
    login(browser, "admin@example.com", "Admin-Strong-2026")
    csrf = token(browser, "/admin/staff")
    last_owner = browser.post(
        "/admin/staff/2/update",
        data={"csrf_token": csrf, "admin_role": "admin", "is_active": "on"},
        follow_redirects=False,
    )
    assert last_owner.status_code == 409
    blocked = browser.post(
        "/admin/customers/1/status",
        data={"csrf_token": csrf, "status": "block"},
        follow_redirects=False,
    )
    assert blocked.status_code == 303
    with SessionLocal() as db:
        assert not db.get(User, 1).is_active
        assert db.scalar(select(AuditLog).where(AuditLog.action == "customers.block"))


def test_backup_integrity_on_temp_db(isolated_db, tmp_path):
    db_source = tmp_path / "isolated.db"
    backup_root = tmp_path / "backups"
    created = create_backup(database=db_source, media_root=tmp_path / "media", root=backup_root)
    path = backup_root / created["name"]
    assert path.is_file()
    details = verify_backup(path)
    assert details["schema_revision"] == "c82f1a6b3d49"
    assert details["files"] == 0
    bad = tmp_path / "bad.zip"
    bad.write_bytes(path.read_bytes()[:-8])
    from pytest import raises

    with raises(BackupError):
        verify_backup(bad)


def test_restore_backup_keeps_media_and_creates_safety_copy(isolated_db, tmp_path):
    import sqlite3

    from app.services.media import upload
    from scripts.restore_backup import restore

    db_path = tmp_path / "isolated.db"
    media_root = tmp_path / "media"
    backups_dir = tmp_path / "backups"
    with SessionLocal() as db:
        asset = upload(db, _image_data(), "test.png", root=media_root)
        db.flush()
        key = asset.storage_key
        original = (media_root / key).read_bytes()
        db.commit()

    first = create_backup(database=db_path, media_root=media_root, root=backups_dir)
    with SessionLocal() as db:
        db.get(Product, 1).name = "Изменён после резервной копии"
        db.commit()
    before = sqlite3.connect(db_path).execute("SELECT name FROM products WHERE id=1").fetchone()[0]
    assert before == "Изменён после резервной копии"
    restored = restore(
        backups_dir / first["name"],
        database=db_path,
        media_root=media_root,
        backup_root=backups_dir,
        confirmed=True,
        server_stopped=True,
    )
    assert restored["previous_backup"] != first["name"]
    assert (backups_dir / restored["previous_backup"]).is_file()
    with sqlite3.connect(db_path) as verification:
        assert verification.execute("SELECT name FROM products WHERE id=1").fetchone()[0] == (
            "Тестовая композиция"
        )
        assert verification.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert (media_root / key).read_bytes() == original
    assert not (media_root.parent / ".maintenance").exists()
