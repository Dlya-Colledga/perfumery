"""Adversarial HTTP checks against disposable databases and media roots."""

import re

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import Brand, Category, Order, Product, ProductVariant, User
from tests.test_store_http import add_to_cart, login


@pytest.mark.parametrize("model", [Product, Brand, Category])
def test_archived_product_cannot_be_purchased(browser, model):
    csrf = login(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    page = browser.get("/checkout")
    assert page.status_code == 200
    fields = dict(
        re.findall(r'name="(idempotency_key|checkout_quote)"\s+value="([^"]+)"', page.text)
    )
    assert len(fields) == 2
    with SessionLocal() as db:
        db.get(model, 1).status = "archived"
        db.commit()
    assert add_to_cart(browser, csrf).status_code == 400
    result = browser.post(
        "/checkout",
        data={
            **fields,
            "csrf_token": csrf,
            "recipient_name": "Test Buyer",
            "phone": "+996 700 111 222",
            "city": "Бишкек",
            "address": "Test address",
            "delivery_method": "courier",
            "payment_method": "cash",
        },
        follow_redirects=False,
    )
    assert result.status_code == 400
    assert (
        browser.post(
            "/cart/remove", data={"csrf_token": csrf, "variant_id": 1}, follow_redirects=False
        ).status_code
        == 303
    )
    with SessionLocal() as db:
        assert db.get(ProductVariant, 1).stock == 2
        assert db.scalar(select(Order.id)) is None


def test_csrf_non_ascii_is_rejected(browser):
    login(browser)
    assert browser.post("/cart/add", data={"csrf_token": "я", "variant_id": 1}).status_code == 403


@pytest.mark.parametrize("kind,model", [("brands", Brand), ("categories", Category)])
def test_old_taxonomy_delete_is_archive_only(browser, kind, model):
    csrf = login(browser, "admin@example.com", "Admin-Strong-2026")
    assert (
        browser.post(
            f"/admin/{kind}/1/delete", data={"csrf_token": csrf}, follow_redirects=False
        ).status_code
        == 303
    )
    with SessionLocal() as db:
        assert db.get(model, 1).status == "archived"
        assert db.get(Product, 1).brand_id == db.get(Product, 1).category_id == 1
        assert db.get(Product, 1).status == "published"


def test_legacy_crud_cannot_edit_protected_resources(browser):
    csrf = login(browser, "admin@example.com", "Admin-Strong-2026")
    with SessionLocal() as db:
        db.get(User, 2).admin_role = "catalog_manager"
        db.commit()
    for path in ("/admin/users/2/edit", "/admin/variants/1/edit", "/admin/images/1/edit"):
        assert browser.post(
            path, data={"csrf_token": csrf, "role": "admin", "stock": 999}
        ).status_code in (403, 404)
    with SessionLocal() as db:
        assert db.get(ProductVariant, 1).stock == 2
        assert db.get(User, 2).admin_role == "catalog_manager"


def test_owner_only_backup_endpoints(browser):
    csrf = login(browser, "admin@example.com", "Admin-Strong-2026")
    assert browser.post("/admin/backups/create", data={}).status_code == 403
    assert (
        browser.post(
            "/admin/backups/create", data={"csrf_token": csrf}, follow_redirects=False
        ).status_code
        == 303
    )
    from app.core.settings import get_settings

    archives = list(get_settings().backup_root.glob("elixir-*.zip"))
    assert len(archives) == 1
    archive = archives[0]
    download = f"/admin/backups/{archive.name}/download"
    delete = f"/admin/backups/{archive.name}/delete"
    assert browser.get(download).status_code == 200
    assert browser.post(delete, data={}).status_code == 403
    with SessionLocal() as db:
        db.get(User, 2).admin_role = "admin"
        db.commit()
    for path in ("/admin/backups", download):
        assert browser.get(path).status_code == 403
    assert browser.post(delete, data={"csrf_token": csrf}).status_code == 403
    assert archive.is_file()


def test_media_upload_public_delivery_and_access(browser):
    from io import BytesIO

    from PIL import Image

    from app.core.settings import get_settings
    from app.models import MediaAsset

    csrf = login(browser, "admin@example.com", "Admin-Strong-2026")
    image = BytesIO()
    Image.new("RGB", (8, 8), (20, 50, 70)).save(image, format="PNG")
    files = {"files": ("cover.png", image.getvalue(), "image/png")}
    data = {"csrf_token": csrf, "asset_type": "banners"}
    assert browser.post("/admin/media/upload", files=files).status_code == 403
    assert (
        browser.post(
            "/admin/media/upload", files=files, data=data, follow_redirects=False
        ).status_code
        == 303
    )
    with SessionLocal() as db:
        asset = db.scalar(select(MediaAsset))
        asset_id, url = asset.id, asset.url
        db.get(User, 2).admin_role = "order_manager"
        db.commit()
    assert browser.get("/admin/media").status_code == 403
    assert browser.post(f"/admin/media/{asset_id}/delete", data=data).status_code == 403
    assert browser.post("/admin/media/upload", files=files, data=data).status_code == 403
    browser.cookies.clear()
    result = browser.get(url)
    assert result.status_code == 200
    assert result.headers["content-type"] == "image/webp"
    assert result.headers["x-content-type-options"] == "nosniff"
    root = get_settings().media_root
    unknown = "banners/" + "f" * 32 + ".webp"
    (root / unknown).write_bytes(result.content)
    assert browser.get("/media/" + unknown).status_code == 404


def test_public_html_escaped(browser):
    from app.models import Banner, Page

    marker = '<img src=x onerror="marker()">'
    with SessionLocal() as db:
        db.get(Product, 1).name = marker
        db.add_all(
            [
                Page(
                    title=marker,
                    slug="literal-markup",
                    content=marker,
                    status="published",
                    is_published=True,
                ),
                Banner(
                    title=marker,
                    placement="home",
                    link_text="Unsafe",
                    link_url="javascript:marker()",
                ),
            ]
        )
        db.commit()
    for url in ("/", "/catalog", "/product/test-perfume", "/pages/literal-markup"):
        result = browser.get(url)
        assert result.status_code == 200
        assert marker not in result.text
        assert "&lt;img" in result.text
        assert 'href="javascript:marker()"' not in result.text
        assert "script-src 'self'" in result.headers["content-security-policy"]


@pytest.mark.parametrize("model", [Product, Brand, Category])
def test_archived_favorites_are_hidden(browser, model):
    from app.models import Favorite

    csrf = login(browser)
    data = {"csrf_token": csrf, "product_id": 1}
    assert browser.post("/favorites/toggle", data=data, follow_redirects=False).status_code == 303
    assert "Тестовая композиция" in browser.get("/favorites").text
    with SessionLocal() as db:
        db.get(model, 1).status = "archived"
        db.commit()
    for path in ("/favorites", "/profile"):
        response = browser.get(path)
        assert response.status_code == 200
        assert "Тестовая композиция" not in response.text
    with SessionLocal() as db:
        assert db.get(Favorite, (1, 1)) is not None
    assert browser.post("/favorites/toggle", data=data, follow_redirects=False).status_code == 303
    assert browser.post("/favorites/toggle", data=data).status_code == 404
    with SessionLocal() as db:
        assert db.get(Favorite, (1, 1)) is None


def test_non_ascii_cookie_signature(browser):
    from app.core.security import GUEST_COOKIE, sign_cookie, verified_cookie

    valid = sign_cookie("test")
    invalid = valid.rsplit(".", 1)[0] + "." + "é" * 64
    assert verified_cookie(valid) == "test"
    assert verified_cookie(invalid) is None
    response = browser.get(
        "/", headers=[(b"cookie", f"{GUEST_COOKIE}={invalid}".encode("latin-1"))]
    )
    assert response.status_code == 200


@pytest.mark.parametrize("item", [None, 1, "invalid", [], {}, {"key": 7}, {"key": "invalid"}])
def test_backup_manifest_bad_entry(isolated_db, tmp_path, item):
    import json
    import zipfile

    from app.services.backups import (
        BACKUP_VERSION,
        DATABASE_NAME,
        MANIFEST_NAME,
        BackupError,
        verify_backup,
    )

    path = tmp_path / "malformed.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            MANIFEST_NAME,
            json.dumps(
                {
                    "format": BACKUP_VERSION,
                    "database": {"filename": DATABASE_NAME},
                    "media": [item],
                }
            ),
        )
        archive.writestr(DATABASE_NAME, b"")
    with pytest.raises(BackupError):
        verify_backup(path)


def test_non_ascii_checkout_signature(browser):
    csrf = login(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    fields = dict(
        re.findall(
            r'name="(idempotency_key|checkout_quote)"\s+value="([^"]+)"',
            browser.get("/checkout").text,
        )
    )
    fields["checkout_quote"] = fields["checkout_quote"].rsplit(".", 1)[0] + "." + "я" * 64
    response = browser.post(
        "/checkout",
        data={
            **fields,
            "csrf_token": csrf,
            "recipient_name": "Test Buyer",
            "phone": "+996 700 111 222",
            "city": "Бишкек",
            "address": "Test address",
            "delivery_method": "courier",
            "payment_method": "cash",
        },
        follow_redirects=False,
    )
    assert response.status_code == 400
    with SessionLocal() as db:
        assert db.scalar(select(Order.id)) is None
        assert db.get(ProductVariant, 1).stock == 2
