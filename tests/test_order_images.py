"""Order covers use catalog media while purchased values remain snapshots."""

import re
from io import BytesIO

from PIL import Image

from app.core.database import SessionLocal
from app.models import (
    PRODUCT_PLACEHOLDER_URL,
    Order,
    Product,
    ProductImage,
    ProductVariant,
    PromoCode,
)
from app.services.media import get_url, upload
from app.services.site_settings import set_value
from tests.test_store_http import add_to_cart, login


def _add_cover(db, color, primary):
    raw = BytesIO()
    Image.new("RGB", (24, 32), color).save(raw, format="PNG")
    asset = upload(db, raw.getvalue(), "cover.png")
    url = get_url(asset)
    db.add(
        ProductImage(
            product_id=1,
            media_asset_id=asset.id,
            path=url,
            sort_order=int(primary),
            is_primary=primary,
        )
    )
    return url


def _place_order(browser, csrf, *, delivery_method="pickup"):
    checkout = browser.get("/checkout")
    assert checkout.status_code == 200
    payload = {
        field: re.search(rf'name="{field}"\s+value="([^"]+)"', checkout.text).group(1)
        for field in ("idempotency_key", "checkout_quote")
    }
    payload.update(
        csrf_token=csrf,
        recipient_name="Покупатель Тест",
        phone="+996 700 111 222",
        city="Бишкек",
        address="Чуй 1",
        delivery_method=delivery_method,
        payment_method="cash",
    )
    response = browser.post("/checkout", data=payload, follow_redirects=False)
    assert response.status_code == 303
    return response.headers["location"]


def _assert_totals(html, expected):
    for label, value in expected.items():
        assert re.search(rf"<span>{label}</span>\s*<strong>{re.escape(value)}</strong>", html), (
            label,
            value,
        )


def test_order_uses_primary_media_and_preserves_snapshot_when_archived(browser):
    with SessionLocal() as db:
        _add_cover(db, "red", False)
        cover = _add_cover(db, "blue", True)
        promo = PromoCode(code="ORDER10", discount_type="percent", discount_value=10)
        db.add(promo)
        db.commit()
        promo_id = promo.id

    csrf = login(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    assert (
        browser.post(
            "/cart/promo", data={"csrf_token": csrf, "code": "ORDER10"}, follow_redirects=False
        ).status_code
        == 303
    )
    for path in ("/cart", "/checkout"):
        response = browser.get(path)
        assert response.status_code == 200
        assert f'src="{cover}"' in response.text
    order_path = _place_order(browser, csrf, delivery_method="courier")
    assert browser.get(cover).headers["content-type"] == "image/webp"

    with SessionLocal() as db:
        product = db.get(Product, 1)
        product.name = "Переименованный товар"
        product.status = "archived"
        product.is_active = False
        variant = db.get(ProductVariant, 1)
        variant.is_active = False
        variant.price_tyiyn = 300_000
        db.get(PromoCode, promo_id).discount_value = 50
        set_value(db, "delivery.courier_fee_tyiyn", "50000")
        db.commit()

    response = browser.get(order_path)
    assert response.status_code == 200
    assert f'src="{cover}"' in response.text
    assert "Тестовая композиция" in response.text
    assert "Переименованный товар" not in response.text
    assert "1 250 сом" in response.text
    assert "3 000 сом" not in response.text
    _assert_totals(
        response.text,
        {
            "Товары": "1 250 сом",
            "Скидка": "− 125 сом",
            "Доставка": "200 сом",
            "Итого": "1 325 сом",
        },
    )
    for path in ("/profile", "/orders"):
        assert "1 325 сом" in browser.get(path).text

    browser.cookies.clear()
    login(browser, "admin@example.com", "Admin-Strong-2026")
    admin_page = browser.get(f"/admin{order_path}")
    assert admin_page.status_code == 200
    assert f'src="{cover}"' in admin_page.text
    assert "Тестовая композиция" in admin_page.text
    assert "1 250 сом" in admin_page.text


def test_order_without_variant_has_placeholder_and_snapshot(browser):
    csrf = login(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    order_path = _place_order(browser, csrf)
    order_id = int(order_path.rsplit("/", 1)[-1])

    response = browser.get(order_path)
    assert f'src="{PRODUCT_PLACEHOLDER_URL}"' in response.text
    _assert_totals(
        response.text,
        {
            "Товары": "1 250 сом",
            "Скидка": "0 сом",
            "Доставка": "0 сом",
            "Итого": "1 250 сом",
        },
    )
    with SessionLocal() as db:
        db.get(Order, order_id).items[0].variant_id = None
        db.commit()

    response = browser.get(order_path)
    assert response.status_code == 200
    assert f'src="{PRODUCT_PLACEHOLDER_URL}"' in response.text
    assert "Тестовая композиция" in response.text
    assert "1 250 сом" in response.text
    assert browser.get(PRODUCT_PLACEHOLDER_URL).status_code == 200

    browser.cookies.clear()
    login(browser, "admin@example.com", "Admin-Strong-2026")
    response = browser.get(f"/admin{order_path}")
    assert response.status_code == 200
    assert f'src="{PRODUCT_PLACEHOLDER_URL}"' in response.text
    assert "TEST-050" in response.text
    assert "Тестовая композиция" in response.text
    assert "1 250 сом" in response.text
