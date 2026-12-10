import csv
import io
import re

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import Product, ProductImage, ProductVariant, StockMovement, User
from tests.test_store_http import login, token


def payload(*rows):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["slug", "name", "brand_slug", "category_slug", "sku", "volume_ml", "price_som", "stock"]
    )
    writer.writerows(rows)
    return output.getvalue().encode()


def test_preview_and_apply_preserve_ids(isolated_db):
    from app.services.catalog_csv import apply_import, preview_import

    raw = payload(["test-perfume", "Updated", "test-brand", "unisex", "TEST-050", 50, "1234.56", 7])
    with SessionLocal() as db:
        db.add(ProductImage(product_id=1, path="/static/images/products/test-perfume.webp"))
        db.commit()
        preview = preview_import(db, raw, "update")
        assert preview.valid
        assert db.get(ProductVariant, 1).price_tyiyn == 125000
        assert db.get(Product, 1).name != "Updated"
        apply_import(db, raw, "update", actor_id=2, expected=preview.fingerprint)
        assert db.get(ProductVariant, 1).price_tyiyn == 123456
        assert db.get(ProductVariant, 1).stock == 7
        assert db.get(Product, 1).name == "Updated"
        movement = db.scalar(select(StockMovement).where(StockMovement.variant_id == 1))
        assert movement.quantity_delta == 5


def test_invalid_row_prevents_all_writes(isolated_db):
    from app.services.catalog_csv import CsvError, apply_import, preview_import

    raw = payload(
        ["new-one", "One", "test-brand", "unisex", "ONE", 50, "1.23", 0],
        ["new-two", "Two", "test-brand", "unisex", "TWO", 50, "1.234", 0],
    )
    with SessionLocal() as db:
        preview = preview_import(db, raw, "create")
        assert not preview.valid
        assert preview.rows[1].errors
        with pytest.raises(CsvError):
            apply_import(db, raw, "create", actor_id=2, expected=preview.fingerprint)
        assert db.scalar(select(Product).where(Product.slug == "new-one")) is None


def test_export_formula_injection(isolated_db):
    from app.services.catalog_csv import export_catalog

    with SessionLocal() as db:
        db.get(Product, 1).name = '=HYPERLINK("https://example.com")'
        db.commit()
        exported = list(csv.DictReader(io.StringIO(export_catalog(db).decode("utf-8-sig"))))
        assert exported[0]["name"].startswith("'=")


def test_http_permissions_and_preview(browser):
    login(browser, "admin@example.com", "Admin-Strong-2026")
    csrf = token(browser, "/admin/catalog-csv")
    raw = payload(["new-one", "One", "test-brand", "unisex", "ONE", 50, "1.23", 0])
    files = {"file": ("catalog.csv", raw, "text/csv")}
    assert (
        browser.post("/admin/catalog-csv/preview", data={"mode": "create"}, files=files).status_code
        == 403
    )
    response = browser.post(
        "/admin/catalog-csv/preview", data={"mode": "create", "csrf_token": csrf}, files=files
    )
    assert response.status_code == 200
    assert "new-one" in response.text
    assert "Подтвердить импорт" in response.text
    with SessionLocal() as db:
        assert db.scalar(select(Product).where(Product.slug == "new-one")) is None
    fields = dict(
        re.findall(r'name="(fingerprint|signature|payload)" value="([^"]+)"', response.text)
    )
    fields.update(csrf_token=csrf, mode="create")
    tampered = dict(fields, signature="bad")
    assert browser.post("/admin/catalog-csv/apply", data=tampered).status_code == 409
    assert (
        browser.post("/admin/catalog-csv/apply", data=dict(fields, signature="я" * 64)).status_code
        == 409
    )
    result = browser.post("/admin/catalog-csv/apply", data=fields)
    assert result.status_code == 200
    assert "Импорт завершён" in result.text
    assert browser.post("/admin/catalog-csv/apply", data=fields).status_code == 409
    with SessionLocal() as db:
        product = db.scalar(select(Product).where(Product.slug == "new-one"))
        assert product.status == "draft"
        assert product.variants[0].price_tyiyn == 123


def test_catalog_manager_allowed_order_manager_denied(browser):
    with SessionLocal() as db:
        db.get(User, 2).admin_role = "catalog_manager"
        db.commit()
    login(browser, "admin@example.com", "Admin-Strong-2026")
    assert browser.get("/admin/catalog-csv").status_code == 200
    assert browser.get("/admin/catalog-csv/export").status_code == 200
    with SessionLocal() as db:
        db.get(User, 2).admin_role = "order_manager"
        db.commit()
    assert browser.get("/admin/catalog-csv").status_code == 403
    assert browser.get("/admin/catalog-csv/export").status_code == 403


def test_stale_preview_rejected(isolated_db):
    from app.services.catalog_csv import CsvError, apply_import, preview_import

    raw = payload(["test-perfume", "Updated", "test-brand", "unisex", "TEST-050", 50, "1234.56", 7])
    with SessionLocal() as db:
        db.add(ProductImage(product_id=1, path="/static/images/products/test-perfume.webp"))
        db.commit()
        preview = preview_import(db, raw, "update")
        assert preview.valid
        with SessionLocal() as other:
            other.get(ProductVariant, 1).stock = 9
            other.commit()
        with pytest.raises(CsvError):
            apply_import(db, raw, "update", actor_id=2, expected=preview.fingerprint)
        assert db.get(ProductVariant, 1).stock == 9


def test_limits_and_duplicate_skus(isolated_db):
    from app.services.catalog_csv import MAX_BYTES, MAX_ROWS, CsvError, preview_import

    row = ["new-one", "One", "test-brand", "unisex", "ONE", 50, "1.23", 0]
    with SessionLocal() as db:
        with pytest.raises(CsvError):
            preview_import(db, b"x" * (MAX_BYTES + 1), "create")
        with pytest.raises(CsvError):
            preview_import(db, payload(*([row] * (MAX_ROWS + 1))), "create")
        assert not preview_import(db, payload(row, row), "create").valid


def test_cannot_publish_without_photo_or_disable_last_active_sku(isolated_db):
    from app.services.catalog_csv import preview_import

    header = payload().decode().strip() + ",status,variant_active\r\n"
    with SessionLocal() as db:
        raw = (header + "new-one,One,test-brand,unisex,ONE,50,1.23,0,published,1\r\n").encode()
        assert not preview_import(db, raw, "create").valid
        raw = (
            header + "test-perfume,Updated,test-brand,unisex,TEST-050,50,1.23,0,published,0\r\n"
        ).encode()
        assert not preview_import(db, raw, "update").valid
        db.get(Product, 1).status = "draft"
        db.commit()
        raw = raw.replace(b"published,0", b"published,1")
        assert not preview_import(db, raw, "update").valid


def test_export_import_roundtrip(isolated_db):
    from app.services.catalog_csv import apply_import, export_catalog, preview_import

    with SessionLocal() as db:
        product = db.get(Product, 1)
        product.images.append(ProductImage(path="/static/images/products/test-perfume.webp"))
        product.name = "=SUM(1,2)"
        product.description = "'Quoted\ntext"
        db.commit()
        raw = export_catalog(db)
        preview = preview_import(db, raw, "update")
        assert preview.valid
        apply_import(db, raw, "update", actor_id=2, expected=preview.fingerprint)
        assert db.get(Product, 1).name == "=SUM(1,2)"
        assert db.get(Product, 1).description == "'Quoted\ntext"
        assert db.get(ProductVariant, 1).price_tyiyn == 125000
        assert db.scalar(select(StockMovement)) is None


@pytest.mark.parametrize(
    "path", ["/%2fexample.org", "/%252fexample.org", "/\\example.org", "//example.org"]
)
def test_csv_rejects_invalid_canonical_url(isolated_db, path):
    from app.services.catalog_csv import preview_import

    raw = (
        payload().decode().strip()
        + ",canonical_url\r\n"
        + f"new-one,One,test-brand,unisex,ONE,50,1.23,0,{path}\r\n"
    ).encode()
    with SessionLocal() as db:
        preview = preview_import(db, raw, "create")
        assert not preview.valid
        assert "Canonical URL" in preview.rows[0].errors[0]
