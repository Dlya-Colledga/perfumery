"""End-to-end catalog importer regression checks on an isolated SQLite database."""

from io import BytesIO

from PIL import Image
from sqlalchemy import func, select, text

from app.core.database import SessionLocal
from app.models import (
    Brand,
    Collection,
    MediaAsset,
    Product,
    ProductImage,
    ProductNote,
    ProductVariant,
    StockMovement,
    User,
)
from app.services.inventory import change_stock
from app.services.media import get_url, upload
from scripts.import_catalog import MOCK_ORIGINAL, import_catalog, load_catalog


def _sample_image(color: str = "#E8DFD2") -> bytes:
    output = BytesIO()
    Image.new("RGB", (280, 320), color).save(output, format="PNG")
    return output.getvalue()


def test_real_catalog_import_is_idempotent_and_preserves_admin_edits(isolated_db, tmp_path):
    data = load_catalog()
    with SessionLocal() as db, db.begin():
        placeholder = upload(
            db,
            _sample_image(),
            MOCK_ORIGINAL,
            asset_type="general",
            alt_text="Временная иллюстрация аромата",
        )
        placeholder_id = placeholder.id
    without_staged_images = tmp_path / "empty-brand-images"
    first = import_catalog(data, assets=without_staged_images)
    assert first["products_created"] == 52
    assert first["products_published"] == 52
    assert first["placeholder_id"] == placeholder_id
    assert first["variants_created"] == len(data["variants"])
    assert first["product_images_linked"] == 52
    assert first["notes_created"] > 0
    assert first["collections_created"] == len(data["collections"])
    slug = data["products"][0]["slug"]
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Brand)) == 14  # one test brand
        assert db.scalar(select(func.count()).select_from(Product)) == 53  # one test product
        assert db.scalar(select(func.count()).select_from(Collection)) == len(data["collections"])
        assert (
            db.scalar(
                select(func.count())
                .select_from(ProductNote)
                .join(Product, ProductNote.product_id == Product.id)
                .where(Product.slug.in_([x["slug"] for x in data["products"]]))
            )
            == first["pyramid_links_created"]
        )
        product_images = db.scalars(
            select(ProductImage)
            .join(Product, Product.id == ProductImage.product_id)
            .where(Product.slug.in_([x["slug"] for x in data["products"]]))
        ).all()
        assert len(product_images) == 52
        assert {x.media_asset_id for x in product_images} == {placeholder_id}
        assert all(x.is_primary and "Временная" in x.alt_text for x in product_images)
        count_movements = db.scalar(select(func.count()).select_from(StockMovement))

    with SessionLocal() as db, db.begin():
        product = db.scalar(select(Product).where(Product.slug == slug))
        product.description = "Изменённое администратором описание"
        variant = product.variants[0]
        variant.price_tyiyn = 765_432
        change_stock(db, variant, 3, movement_type="receipt", reason="Поставка для проверки")
        real_image = upload(
            db,
            _sample_image("#D1C3B4"),
            "user-photo.png",
            asset_type="products",
            alt_text="Фото, добавленное пользователем",
        )
        product.images[0].media_asset_id = real_image.id
        product.images[0].path = get_url(real_image)
        real_asset_id = real_image.id
        variant_id, expected_stock = variant.id, variant.stock

    second = import_catalog(data, assets=without_staged_images)
    assert second.get("products_created", 0) == 0
    assert second.get("variants_created", 0) == 0
    assert second.get("product_images_linked", 0) == 0
    assert second.get("pyramid_links_created", 0) == 0
    with SessionLocal() as db:
        product = db.scalar(select(Product).where(Product.slug == slug))
        variant = db.get(ProductVariant, variant_id)
        assert product.description == "Изменённое администратором описание"
        assert variant.price_tyiyn == 765_432
        assert variant.stock == expected_stock
        assert product.images[0].media_asset_id == real_asset_id
        assert db.scalar(select(func.count()).select_from(StockMovement)) == count_movements + 1
        assert not db.execute(text("PRAGMA foreign_key_check")).all()
        assert db.scalar(select(func.count()).select_from(User)) == 3
        assert db.scalar(select(func.count()).select_from(MediaAsset)) == 2


def test_missing_placeholder_keeps_new_aromas_as_drafts(isolated_db, tmp_path):
    result = import_catalog(load_catalog(), assets=tmp_path / "absent-images")
    assert result["products_created"] == 52
    assert result["products_without_placeholder"] == 52
    assert result["drafts_not_ready"] == 52
    with SessionLocal() as db:
        products = db.scalars(
            select(Product).where(Product.slug.in_([x["slug"] for x in load_catalog()["products"]]))
        ).all()
        assert len(products) == 52
        assert all(x.status == "draft" and not x.is_active for x in products)
        assert not db.execute(text("PRAGMA foreign_key_check")).all()
