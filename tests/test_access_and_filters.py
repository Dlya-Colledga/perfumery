"""Client cannot change permissions, ownership, inventory or checkout prices."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import SessionLocal
from app.main import app
from app.models import CartItem, Order, ProductVariant, User
from app.services.store import checkout
from tests.test_store_http import add_to_cart, login, token


def test_order_idor_and_customer_admin_boundary(browser):
    csrf = login(browser)
    assert add_to_cart(browser, csrf).status_code == 303
    order = checkout(
        user_id=1,
        guest_token=None,
        idempotency_key=uuid4().hex,
        recipient_name="Покупатель",
        phone="+996 700 111 222",
        city="Бишкек",
        address="Тест",
        delivery_method="pickup",
        payment_method="cash",
    )
    assert browser.get(f"/orders/{order.id}").status_code == 200
    browser.cookies.clear()
    other_csrf = login(browser, "other@example.com", "Another-Strong-2026")
    assert browser.get(f"/orders/{order.id}").status_code == 404
    assert (
        browser.post(f"/orders/{order.id}/cancel", data={"csrf_token": other_csrf}).status_code
        == 409
    )
    assert browser.get("/admin/users").status_code == 403
    with SessionLocal() as db:
        assert db.get(Order, order.id).status == "pending"


def test_no_html_form_or_external_origin_bypasses_csrf(browser):
    response = browser.post("/cart/add", data={"variant_id": 1, "quantity": 1})
    assert response.status_code == 403
    csrf = token(browser)
    external = browser.post(
        "/cart/add",
        data={"variant_id": 1, "quantity": 1, "csrf_token": csrf},
        headers={"Origin": "https://evil.example"},
    )
    assert external.status_code == 403
    with SessionLocal() as db:
        assert db.scalars(select(CartItem)).first() is None


def test_favorite_toggle_does_not_redirect_to_attacker_from_referer(browser):
    csrf = login(browser)
    result = browser.post(
        "/favorites/toggle",
        data={"csrf_token": csrf, "product_id": 1},
        headers={"Referer": "http://testserver//external.example/steal"},
        follow_redirects=False,
    )
    assert result.status_code == 303
    assert result.headers["location"] == "/favorites"


def test_quantity_and_client_supplied_prices_are_ignored(browser):
    csrf = login(browser)
    too_many = add_to_cart(browser, csrf, quantity=10)
    assert too_many.status_code == 400
    response = browser.post(
        "/cart/add",
        data={"variant_id": 1, "quantity": 1, "price_tyiyn": 1, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert response.status_code == 303
    order = checkout(
        user_id=1,
        guest_token=None,
        idempotency_key=uuid4().hex,
        recipient_name="Покупатель",
        phone="+996 700 111 222",
        city="Бишкек",
        address="Тест",
        delivery_method="pickup",
        payment_method="cash",
    )
    assert order.total_tyiyn == 125_000
    assert order.items[0].unit_price_tyiyn == 125_000
    with SessionLocal() as db:
        assert db.get(ProductVariant, 1).stock == 1


def test_finder_skips_out_of_stock_and_budget(browser):
    csrf = token(browser, "/finder")
    response = browser.post(
        "/finder",
        data={
            "csrf_token": csrf,
            "category": "unisex",
            "family": "woody",
            "occasion": "evening",
            "season": "winter",
            "intensity": "5",
            "budget": "10",
        },
    )
    assert response.status_code == 200
    assert "Тестовая композиция" not in response.text
    with SessionLocal() as db:
        db.get(ProductVariant, 1).stock = 0
        db.commit()
    response = browser.post(
        "/finder",
        data={
            "csrf_token": csrf,
            "category": "unisex",
            "family": "woody",
            "occasion": "evening",
            "season": "winter",
            "intensity": "5",
            "budget": "9000",
        },
    )
    assert response.status_code == 200
    assert "Тестовая композиция" not in response.text


def test_login_rate_limit_blocks_repeated_guesses(browser):
    csrf = token(browser, "/auth/login")
    for _ in range(7):
        result = browser.post(
            "/auth/login",
            data={"csrf_token": csrf, "email": "guess@example.com", "password": "wrong"},
        )
        assert result.status_code == 400
    result = browser.post(
        "/auth/login",
        data={"csrf_token": csrf, "email": "guess@example.com", "password": "wrong"},
    )
    assert result.status_code == 429


def test_registration_throttled_without_argon2_cpu_exhaustion(browser):
    csrf = token(browser, "/auth/register")
    for index in range(10):
        result = browser.post(
            "/auth/register",
            data={
                "csrf_token": csrf,
                "email": f"invalid-{index}@example.com",
                "first_name": "A",  # Fails fast before hashing the password.
                "password": "Example-Password-2026!",
                "password_confirm": "Example-Password-2026!",
            },
        )
        assert result.status_code == 400
    blocked = browser.post(
        "/auth/register",
        data={
            "csrf_token": csrf,
            "email": "additional@example.com",
            "first_name": "Пример",
            "password": "Example-Password-2026!",
            "password_confirm": "Example-Password-2026!",
        },
    )
    assert blocked.status_code == 429


def test_login_throttle_cache_has_finite_capacity():
    from app.routers.auth import _ATTEMPTS, _IP_ATTEMPTS, _MAX_KEYS, _record_failed_login

    for number in range(_MAX_KEYS + 12):
        _record_failed_login(f"ip{number}:user@example.com", f"ip{number}")
    assert len(_ATTEMPTS) <= _MAX_KEYS
    assert len(_IP_ATTEMPTS) <= _MAX_KEYS


def test_unknown_login_runs_dummy_password_verification(browser, monkeypatch):
    import app.routers.auth as auth_module

    observed = []
    original = auth_module.check_password

    def wrapped(password, password_hash):
        observed.append(password_hash)
        return original(password, password_hash)

    monkeypatch.setattr(auth_module, "check_password", wrapped)
    csrf = token(browser, "/auth/login")
    result = browser.post(
        "/auth/login",
        data={"csrf_token": csrf, "email": "unknown@example.com", "password": "incorrect"},
    )
    assert result.status_code == 400
    assert auth_module._DUMMY_PASSWORD_HASH in observed


def test_parallel_registration_same_email_returns_controlled_conflict(isolated_db):
    def signup():
        with TestClient(app) as client:
            csrf = token(client, "/auth/register")
            return client.post(
                "/auth/register",
                data={
                    "csrf_token": csrf,
                    "email": "parallel@example.com",
                    "first_name": "Покупатель",
                    "password": "UniqueSecurePassword-2026",
                    "password_confirm": "UniqueSecurePassword-2026",
                },
                follow_redirects=False,
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: signup(), range(2)))
    assert sorted(results) == [303, 409]
    with SessionLocal() as db:
        assert len(db.scalars(select(User).where(User.email == "parallel@example.com")).all()) == 1


def test_production_alias_enforces_secret_strength(isolated_db, monkeypatch):
    from app.core.settings import get_settings

    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("SESSION_SECRET", "x")
    monkeypatch.setenv("SECURE_COOKIES", "false")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="Production requires strong SESSION_SECRET"):
        with TestClient(app):
            pass
    get_settings.cache_clear()


def test_invalid_checkout_data_does_not_create_an_order(browser):
    csrf = login(browser)
    add_to_cart(browser, csrf)
    response = browser.post(
        "/checkout",
        data={
            "csrf_token": csrf,
            "idempotency_key": uuid4().hex,
            "recipient_name": "Тест",
            "phone": "abc",
            "city": "Бишкек",
            "address": "Тест",
            "delivery_method": "courier",
            "payment_method": "cash",
        },
    )
    assert response.status_code == 400
    with SessionLocal() as db:
        assert db.scalar(select(Order.id).where(Order.user_id == 1)) is None
