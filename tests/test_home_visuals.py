"""Homepage Hero image and editorial photographs use the local media service."""

import re
from io import BytesIO

from PIL import Image

from app.core.database import SessionLocal
from app.models import Product, ProductImage
from app.services.media import upload
from app.services.site_settings import set_value


def _image(color):
    buffer = BytesIO()
    Image.new("RGBA", (60, 80), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _editorial_src(html, section):
    match = re.search(
        rf'<section class="editorial-split" aria-labelledby="{section}">\s*'
        r'<div class="editorial-split__visual[^\"]*"><img src="([^"]+)"',
        html,
    )
    assert match is not None, section
    return match.group(1)


def test_home_uses_legacy_fallback_when_media_has_no_images(browser):
    result = browser.get("/")
    assert result.status_code == 200
    assert "La beauté du parfum" not in result.text
    assert _editorial_src(result.text, "finder-title") == "/static/images/ritual.webp"
    assert _editorial_src(result.text, "gift-title") == "/static/images/gift-editorial.webp"


def test_hero_and_random_editorial_photos_from_media(browser, monkeypatch):
    from app.services import content

    with SessionLocal() as db:
        hero = upload(
            db,
            _image((210, 190, 150, 220)),
            "hero-product.png",
            asset_type="general",
            alt_text="Новый флакон для Hero",
        )
        set_value(db, "ui.hero_media_id", str(hero.id))
        first_asset = upload(db, _image((255, 40, 20, 255)), "first.png")
        second_asset = upload(db, _image((15, 55, 240, 255)), "second.png")
        db.add(
            Product(
                id=2,
                name="Ещё один аромат",
                slug="second-perfume",
                brand_id=1,
                category_id=1,
                status="published",
                is_active=True,
            )
        )
        db.flush()
        db.add_all(
            [
                ProductImage(
                    product_id=1,
                    path=first_asset.url,
                    media_asset_id=first_asset.id,
                    is_primary=True,
                    sort_order=0,
                ),
                ProductImage(
                    product_id=2,
                    path=second_asset.url,
                    media_asset_id=second_asset.id,
                    is_primary=True,
                    sort_order=0,
                ),
            ]
        )
        hero_url, photo_urls = hero.url, {first_asset.url, second_asset.url}
        db.commit()

    # Assert sampling happens on each HTTP request, not once at process startup.
    calls = []

    def rotating_sample(items, count):
        calls.append(count)
        return (items if len(calls) % 2 else list(reversed(items)))[:count]

    monkeypatch.setattr(content, "sample", rotating_sample)
    first = browser.get("/")
    second = browser.get("/")
    assert first.status_code == second.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    assert f'src="{hero_url}"' in first.text
    assert "Новый флакон для Hero" in first.text
    assert "La beauté du parfum" not in first.text
    first_photos = (
        _editorial_src(first.text, "finder-title"),
        _editorial_src(first.text, "gift-title"),
    )
    second_photos = (
        _editorial_src(second.text, "finder-title"),
        _editorial_src(second.text, "gift-title"),
    )
    assert set(first_photos) == set(second_photos) == photo_urls
    assert second_photos == first_photos[::-1]
    assert calls == [2, 2]
    assert browser.get(hero_url).headers["content-type"] == "image/webp"
