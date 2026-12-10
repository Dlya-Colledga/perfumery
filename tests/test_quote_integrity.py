"""A buyer must reconfirm price or coupon changes before purchase."""

import re
from uuid import uuid4

import pytest

from app.core.database import SessionLocal
from app.models import CartItem, Product, ProductVariant, PromoCode
from app.services.store import ShopError, cart_for, checkout, summary
from tests.test_store_http import add_to_cart, login


def _order_payload(csrf: str, quote: str = "") -> dict[str, str]:
    return {
        "csrf_token": csrf,
        "checkout_quote": quote,
        "idempotency_key": uuid4().hex,
        "recipient_name": "Покупатель Тест",
        "phone": "+996 700 100 100",
        "city": "Бишкек",
        "address": "Чуй, 1",
        "delivery_method": "courier",
        "payment_method": "cash",
    }


def test_changed_price_requires_new_confirmation(browser):
    csrf = login(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    response = browser.get("/checkout")
    match = re.search(r'name="checkout_quote"\s+value="([^"]+)"', response.text)
    assert match is not None
    quote = match.group(1)
    with SessionLocal() as db:
        db.get(ProductVariant, 1).price_tyiyn += 20_000
        db.commit()
    changed = browser.post("/checkout", data=_order_payload(csrf, quote))
    assert changed.status_code == 400
    assert "измен" in changed.text.lower() or "проверь" in changed.text.lower()


def test_equal_price_sku_replacement_requires_new_confirmation(browser):
    csrf = login(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    response = browser.get("/checkout")
    quote_match = re.search(r'name="checkout_quote"\s+value="([^"]+)"', response.text)
    assert quote_match is not None
    with SessionLocal() as db:
        db.add(
            Product(
                id=2,
                slug="other-perfume",
                name="Другой флакон",
                description="Другая композиция",
                brand_id=1,
                category_id=1,
                family_id=1,
                gender="unisex",
                season="winter",
                occasion="evening",
                intensity=4,
                concentration="EDP",
                is_active=True,
            )
        )
        db.flush()
        db.add(
            ProductVariant(
                id=2,
                product_id=2,
                sku="OTHER-050",
                volume_ml=50,
                price_tyiyn=125_000,
                stock=2,
                is_active=True,
            )
        )
        db.flush()
        db.query(CartItem).filter(CartItem.variant_id == 1).update({"variant_id": 2})
        db.commit()
    result = browser.post("/checkout", data=_order_payload(csrf, quote_match.group(1)))
    assert result.status_code == 400


def test_second_buyer_cannot_silently_lose_promo_discount(isolated_db):
    with SessionLocal() as db:
        promo = PromoCode(
            code="ONLYONE",
            discount_type="percent",
            discount_value=20,
            min_subtotal_tyiyn=0,
            per_user_limit=1,
            usage_limit=1,
            used_count=0,
            is_active=True,
        )
        db.add(promo)
        db.flush()
        for buyer_id in (1, 3):
            cart = cart_for(db, buyer_id, None)
            cart.promo_code_id = promo.id
            db.add(CartItem(cart_id=cart.id, variant_id=1, quantity=1))
            db.flush()
            assert summary(db, cart)["discount"] == 25_000
        db.commit()

    def buy(buyer_id):
        return checkout(
            user_id=buyer_id,
            guest_token=None,
            idempotency_key=uuid4().hex,
            recipient_name="Покупатель",
            phone="+996 700 100 100",
            city="Бишкек",
            address="Чуй",
            delivery_method="pickup",
            payment_method="cash",
        )

    first = buy(1)
    assert first.discount_tyiyn == 25_000
    with pytest.raises(ShopError, match="Промокод|промокод|Лимит"):
        buy(3)
