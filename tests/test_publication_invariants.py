"""Publishing remains valid after catalog edits, not only at first publish."""

from io import BytesIO

from PIL import Image
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import Category, Product, ProductImage, ProductVariant
from app.services.media import get_url, upload
from tests.test_store_http import login, token


def _single_published_photo(tmp_path):
    stream = BytesIO()
    Image.new("RGB", (32, 32), (110, 80, 70)).save(stream, format="PNG")
    with SessionLocal() as db:
        asset = upload(db, stream.getvalue(), "published-photo.png", root=tmp_path / "media")
        image = ProductImage(
            product_id=1,
            media_asset_id=asset.id,
            path=get_url(asset),
            alt_text="Test",
            sort_order=0,
            is_primary=True,
        )
        db.add(image)
        db.commit()
        return image.id


def test_published_product_cannot_lose_its_last_photo_or_sku(browser, tmp_path):
    image_id = _single_published_photo(tmp_path)
    login(browser, "admin@example.com", "Admin-Strong-2026")
    csrf = token(browser, "/admin/products/1/edit")

    removed = browser.post(
        f"/admin/products/1/images/{image_id}/remove",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert removed.status_code == 409

    archived = browser.post(
        "/admin/products/1/variants/1/archive",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert archived.status_code == 409
    with SessionLocal() as db:
        assert db.get(ProductVariant, 1).is_active
        assert db.get(ProductImage, image_id) is not None
        assert db.get(Product, 1).status == "published"


def test_editor_rejects_encoded_network_canonical_and_archived_category(browser, tmp_path):
    _single_published_photo(tmp_path)
    login(browser, "admin@example.com", "Admin-Strong-2026")
    csrf = token(browser, "/admin/products/1/edit")

    response = browser.post(
        "/admin/products/1/edit",
        data={
            "csrf_token": csrf,
            "name": "Тестовая композиция",
            "slug": "test-perfume",
            "brand_id": "1",
            "category_id": "1",
            "family_id": "1",
            "description": "Демо продукт для тестов",
            "concentration": "EDP",
            "gender": "unisex",
            "season": "winter",
            "occasion": "evening",
            "intensity": "4",
            "status": "published",
            "canonical_url": "/%252fexample.org",
        },
        follow_redirects=False,
    )
    assert response.status_code == 200
    assert "Некорректный канонический путь" in response.text

    with SessionLocal() as db:
        assert db.get(Product, 1).canonical_url is None
        db.add(Category(slug="hidden-category", name="Не показывать", status="archived"))
        db.commit()
        category_id = db.scalar(select(Category.id).where(Category.slug == "hidden-category"))
    response = browser.post(
        "/admin/products/bulk",
        data={
            "csrf_token": csrf,
            "action": "category",
            "selected": "1",
            "category_id": str(category_id),
        },
        follow_redirects=False,
    )
    assert response.status_code == 409
    with SessionLocal() as db:
        assert db.get(Product, 1).category_id == 1
