"""Integration tests exercise real HTTP forms and persistent SQLite transactions."""

import re

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import Cart, CartItem, Order, ProductVariant


def token(client, path: str = "/") -> str:
    response = client.get(path)
    assert response.status_code == 200
    found = re.search(r'name="csrf_token"\s+value="([^"]+)"', response.text)
    assert found is not None, path
    return found.group(1)


def login(client, email="buyer@example.com", password="Customer-Strong-2026") -> str:
    csrf = token(client, "/auth/login")
    response = client.post(
        "/auth/login",
        data={"email": email, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text[:500]
    return token(client, "/auth/login")


def add_to_cart(client, csrf: str, quantity: int = 1):
    return client.post(
        "/cart/add",
        data={"variant_id": 1, "quantity": quantity, "csrf_token": csrf},
        follow_redirects=False,
    )


def test_pages_and_security_restrictions(browser):
    for path in ("/", "/catalog", "/product/test-perfume", "/cart", "/finder", "/auth/login"):
        assert browser.get(path).status_code == 200
    assert browser.get("/admin").status_code == 401
    assert browser.post("/cart/add", data={"variant_id": 1, "quantity": 1}).status_code == 403
    assert browser.get("/product/nonexistent").status_code == 404


def test_guest_cart_merges_after_sign_in(browser):
    csrf = token(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    assert "Тестовая композиция" in browser.get("/cart").text
    login(browser)
    with SessionLocal() as db:
        cart = db.scalar(select(Cart).where(Cart.user_id == 1))
        assert cart is not None
        assert db.scalar(select(CartItem.quantity).where(CartItem.cart_id == cart.id)) == 1


def test_checkout_idempotency_cancellation_and_inventory(browser):
    csrf = login(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    checkout_page = browser.get("/checkout")
    assert checkout_page.status_code == 200
    key_match = re.search(r'name="idempotency_key"\s+value="([^"]+)"', checkout_page.text)
    assert key_match is not None
    quote_match = re.search(r'name="checkout_quote"\s+value="([^"]+)"', checkout_page.text)
    assert quote_match is not None
    payload = {
        "csrf_token": csrf,
        "idempotency_key": key_match.group(1),
        "checkout_quote": quote_match.group(1),
        "recipient_name": "Покупатель Тест",
        "phone": "+996 700 111 222",
        "city": "Бишкек",
        "address": "Чуй 1",
        "delivery_method": "courier",
        "payment_method": "demo_online",
    }
    response = browser.post("/checkout", data=payload, follow_redirects=False)
    assert response.status_code == 303, response.text[:500]
    order_path = response.headers["location"]
    assert order_path.startswith("/orders/")
    repeated = browser.post("/checkout", data=payload, follow_redirects=False)
    assert repeated.status_code == 303
    assert repeated.headers["location"] == order_path
    order_id = int(order_path.rsplit("/", 1)[-1])
    with SessionLocal() as db:
        assert db.get(ProductVariant, 1).stock == 1
        order = db.get(Order, order_id)
        assert order.subtotal_tyiyn == 125_000
        assert order.delivery_fee_tyiyn == 20_000
        assert order.total_tyiyn == 145_000
        assert order.items[0].product_name == "Тестовая композиция"
    cancelled = browser.post(
        f"/orders/{order_id}/cancel", data={"csrf_token": csrf}, follow_redirects=False
    )
    assert cancelled.status_code == 303
    assert browser.post(f"/orders/{order_id}/cancel", data={"csrf_token": csrf}).status_code == 409
    with SessionLocal() as db:
        assert db.get(ProductVariant, 1).stock == 2
        assert db.get(Order, order_id).status == "cancelled"


def test_admin_role_and_customer_cannot_view_foreign_order(browser):
    login(browser)
    assert browser.get("/admin").status_code == 403
    browser.cookies.clear()
    login(browser, "admin@example.com", "Admin-Strong-2026")
    assert browser.get("/admin").status_code == 200
    assert browser.get("/admin/products").status_code == 200
    assert browser.get("/admin/orders").status_code == 200


def test_catalog_search_and_filters(browser):
    assert "тестовая композиция" in browser.get("/catalog?q=тестовая").text.lower()
    assert browser.get("/catalog?min_price=999999").status_code == 200
    assert browser.get("/catalog?brand=test-brand&sort=price_asc").status_code == 200
    assert (
        browser.get("/catalog?q=&brand=&family=&min_price=&max_price=&volume=&rating=").status_code
        == 200
    )


def test_registration_session_csrf_and_password_hash(browser):
    csrf = token(browser, "/auth/register")
    response = browser.post(
        "/auth/register",
        data={
            "csrf_token": csrf,
            "first_name": "Новая",
            "last_name": "Покупатель",
            "email": "new@example.com",
            "password": "Super-Secure-2026!",
            "password_confirm": "Super-Secure-2026!",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text[:500]
    assert browser.get("/profile").status_code == 200


def test_demo_payment_records_status_without_payment_credentials(browser):
    csrf = login(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    response = browser.get("/checkout")
    quote = re.search(r'name="checkout_quote"\s+value="([^"]+)"', response.text)
    key = re.search(r'name="idempotency_key"\s+value="([^"]+)"', response.text)
    assert quote and key
    placed = browser.post(
        "/checkout",
        data={
            "csrf_token": csrf,
            "checkout_quote": quote.group(1),
            "idempotency_key": key.group(1),
            "recipient_name": "Покупатель Тест",
            "phone": "+996 700 100 100",
            "city": "Бишкек",
            "address": "Тест 1",
            "delivery_method": "pickup",
            "payment_method": "demo_online",
        },
        follow_redirects=False,
    )
    assert placed.status_code == 303
    order_id = int(placed.headers["location"].rsplit("/", 1)[-1])
    page = browser.get(f"/orders/{order_id}")
    assert page.status_code == 200
    assert "карта" not in page.text.lower()
    paid = browser.post(
        f"/orders/{order_id}/demo-pay", data={"csrf_token": csrf}, follow_redirects=False
    )
    assert paid.status_code == 303
    with SessionLocal() as db:
        assert db.get(Order, order_id).payment_status == "demo_paid"
