"""Live-browser ÉLIXIR acceptance checks.

Run: uv run pytest -q tests/test_browser_e2e.py
Install browser if needed: uv run playwright install chromium
Optional screenshots:
    ELIXIR_QA_SCREENSHOTS=.qa-worker2 uv run pytest -q tests/test_browser_e2e.py

Migrates and seeds a disposable SQLite DB, starts a local uvicorn process,
and checks real forms and image URLs with real Chromium. Never touches the
project's working databases or network services.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from tests.browser_catalog_fixture import BUYER_EMAILS, MOCK_ORIGINAL

ROOT = Path(__file__).resolve().parents[1]
VIEWPORTS = ((360, 800), (390, 844), (768, 1024), (1024, 768), (1440, 900), (1920, 1080))
CATALOG = ROOT / "data/catalog"
BUYER_PASSWORD = "E2E-Customer-Password-2026!"
ADMIN_PASSWORD = "E2E-Administrator-Password-2026!"


def _run_command(args: list[str], env: dict[str, str]) -> None:
    result = subprocess.run(
        args, cwd=ROOT, env=env, check=False, capture_output=True, text=True, timeout=90
    )
    assert result.returncode == 0, (
        f"Failed: {' '.join(args)}\n"
        f"stdout:\n{result.stdout[-3000:]}\nstderr:\n{result.stderr[-3000:]}"
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _catalog_products() -> dict[str, str]:
    rows = json.loads((CATALOG / "products.json").read_text(encoding="utf-8"))
    products = {f"/product/{row['slug']}": row["name"] for row in rows}
    assert len(rows) == len(products) == 52, "Expected 52 unique real catalog products"
    return products


def _seeded_media(tmp_path: Path, products: dict[str, str]) -> tuple[str, str, str, str]:
    """Inspect the isolated seed result independently of the importer."""
    db_path = tmp_path / "browser-e2e.sqlite"
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        assets = db.execute(
            "SELECT id, storage_key, thumbnail_key FROM media_assets WHERE original_name = ?",
            (MOCK_ORIGINAL,),
        ).fetchall()
        assert len(assets) == 1, assets
        asset_id, storage_key, thumbnail_key = assets[0]
        rows = db.execute(
            "SELECT p.slug, p.name, p.status, p.is_active, i.media_asset_id, i.is_primary "
            "FROM products p LEFT JOIN product_images i ON i.product_id = p.id"
        ).fetchall()
        assert len(rows) == len(products)
        assert {f"/product/{slug}": name for slug, name, *_ in rows} == products
        assert all(row[2:] == ("published", 1, asset_id, 1) for row in rows), rows
        assert set(db.execute("SELECT email FROM users WHERE role = 'customer'")) == {
            (email,) for email in BUYER_EMAILS
        }
        # Both buyers need a purchasable SKU even after the first order.
        purchase = db.execute(
            "SELECT p.slug, v.id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE v.is_active = 1 AND v.stock >= 2 ORDER BY p.id, v.id LIMIT 1"
        ).fetchone()
        assert purchase is not None, "Seed contains no SKU available for both checkout flows"
    return (
        f"/media/{storage_key}",
        f"/media/{thumbnail_key}",
        f"/product/{purchase[0]}",
        str(purchase[1]),
    )


@contextmanager
def _live_server(tmp_path: Path, products: dict[str, str]):
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'browser-e2e.sqlite'}",
            "MEDIA_ROOT": str(tmp_path / "media"),
            "MEDIA_URL": "/media",
            "BACKUP_ROOT": str(tmp_path / "backups"),
            "ENVIRONMENT": "test",
            "DEBUG": "false",
            "SECURE_COOKIES": "false",
            "SESSION_SECRET": secrets.token_hex(32),
            "ELIXIR_BROWSER_BUYER_PASSWORD": BUYER_PASSWORD,
            "ELIXIR_BROWSER_FIXTURE_ROOT": str(tmp_path.resolve()),
            "ELIXIR_ADMIN_EMAIL": "admin@elixir.example.test",
            "ELIXIR_ADMIN_PASSWORD": ADMIN_PASSWORD,
        }
    )
    _run_command([sys.executable, "-m", "alembic", "upgrade", "head"], env)
    _run_command([sys.executable, "-m", "tests.browser_catalog_fixture"], env)
    _run_command([sys.executable, "-m", "scripts.seed"], env)
    media_url, thumbnail_url, purchase_route, purchase_variant = _seeded_media(tmp_path, products)
    base_url = f"http://127.0.0.1:{_free_port()}"
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            base_url.rsplit(":", 1)[-1],
            "--no-access-log",
            "--log-level",
            "error",
        ],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if server.poll() is not None:
                pytest.fail(f"uvicorn exited unexpectedly with code {server.returncode}")
            try:
                with urlopen(base_url + "/health", timeout=0.8) as response:
                    if response.status == 200:
                        break
            except (OSError, URLError):
                time.sleep(0.15)
        else:
            pytest.fail("uvicorn was not ready within 30 seconds")
        yield base_url, media_url, thumbnail_url, purchase_route, purchase_variant
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


def _chromium(playwright):
    try:
        return playwright.chromium.launch(headless=True)
    except PlaywrightError as exc:
        message = str(exc)
        if "Executable doesn't exist" not in message:
            raise
    for command in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        path = shutil.which(command)
        if path:
            return playwright.chromium.launch(headless=True, executable_path=path)
    pytest.skip("No Chromium/Chrome binary; run: uv run playwright install chromium")


def _login(page, base_url: str, email: str, password: str) -> None:
    response = page.goto(base_url + "/auth/login", wait_until="load")
    assert response is not None and response.status == 200
    page.locator('form[action="/auth/login"] input[name="email"]').fill(email)
    page.locator('form[action="/auth/login"] input[name="password"]').fill(password)
    page.locator('form[action="/auth/login"] button[type="submit"]').click()
    page.wait_for_url("**/profile")
    assert page.locator("h1").first.inner_text().strip() == "Личный кабинет"


def _check_layout(page, base_url: str, path: str, width: int, height: int) -> None:
    response = page.goto(base_url + path, wait_until="load")
    assert response is not None and response.status == 200, (
        f"{width}x{height} {path}: HTTP {response.status if response else 'none'}"
    )
    assert urlsplit(page.url).path.rstrip("/") == path.rstrip("/"), page.url
    page.evaluate(
        """async () => {
            await Promise.all([...document.images].map(async image => {
                image.loading = 'eager';
                try { await image.decode(); } catch {}
            }));
        }"""
    )
    metrics = page.evaluate(
        """() => ({
            overflow: document.documentElement.scrollWidth -
                      document.documentElement.clientWidth,
            missing: [...document.images].filter(
                image => !image.complete || image.naturalWidth === 0
            ).map(image => image.currentSrc || image.src)
        })"""
    )
    assert metrics["overflow"] <= 1, f"{width}x{height} {path}: overflow {metrics}"
    assert not metrics["missing"], f"{width}x{height} {path}: missing images {metrics}"


def _check_image_files(context, base_url: str, media_url: str, thumbnail_url: str) -> None:
    paths = [
        "/static/images/hero-editorial.webp",
        "/static/images/ritual.webp",
        "/static/images/gift-editorial.webp",
        "/static/images/categories/women.webp",
        "/static/images/categories/men.webp",
        "/static/images/categories/unisex.webp",
        "/static/images/favicon.svg",
        "/static/images/product-placeholder.svg",
        media_url,
        thumbnail_url,
    ]
    for path in paths:
        response = context.request.get(base_url + path)
        assert response.status == 200, f"Image request failed: {path} HTTP {response.status}"
        assert response.headers["content-type"].startswith("image/"), path
        assert response.body(), f"Empty image: {path}"


def _check_product_pages(page, base_url: str, products: dict[str, str], media_url: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    for route, name in products.items():
        _check_layout(page, base_url, route, 1440, 900)
        assert page.locator(".product-info h1").inner_text().strip() == name, route
        image = page.locator("#product-main-photo")
        assert image.get_attribute("src") == media_url, route
        assert image.evaluate("image => image.currentSrc") == base_url + media_url, route


def _add_product(page, base_url: str, product_route: str, variant_id: str) -> None:
    page.goto(base_url + product_route, wait_until="load")
    variants = page.locator('select[name="variant_id"]')
    assert variants.locator(f'option[value="{variant_id}"]').is_enabled()
    variants.select_option(variant_id)
    page.locator('form.product-purchase button[type="submit"]').click()
    page.wait_for_url("**/cart")
    assert page.locator(".cart-item").count() == 1
    assert page.locator(".cart-item__title a").get_attribute("href") == product_route


def _checkout(page, media_url: str, *, javascript: bool) -> None:
    page.get_by_role("link", name="Оформить заказ").click()
    page.wait_for_url("**/checkout")
    assert page.locator('input[name="checkout_quote"]').input_value()
    assert page.locator('input[name="idempotency_key"]').input_value()
    subtotal = page.locator(".summary-rows > div").first.locator("strong").inner_text().strip()
    page.locator('input[name="recipient_name"]').fill("Покупатель Тест")
    page.locator('input[name="phone"]').fill("+996 700 111 222")
    page.locator('input[name="city"]').fill("Бишкек")
    page.locator('select[name="delivery_method"]').select_option("pickup")
    if javascript:
        assert page.locator("[data-shipping-fee]").inner_text().strip() == "0 сом"
    page.locator('input[name="payment_method"][value="cash"]').check()
    page.locator("#checkout-form button[type=submit]").click()
    page.wait_for_url("**/orders/*")
    assert page.locator("h1").first.inner_text().strip().startswith("Заказ №")
    cover = page.locator(".cart-item__image img")
    assert cover.count() == 1
    assert cover.get_attribute("src") == media_url
    cover.scroll_into_view_if_needed()
    page.wait_for_function("document.querySelector('.cart-item__image img').naturalWidth > 0")
    totals = page.locator(".order-detail__totals > div")
    assert totals.locator("span").all_inner_texts() == ["Товары", "Скидка", "Доставка", "Итого"]
    assert totals.locator("strong").all_inner_texts() == [subtotal, "0 сом", "0 сом", subtotal]
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def _check_orders(tmp_path: Path, variant_id: str) -> None:
    db_path = tmp_path / "browser-e2e.sqlite"
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT u.email, o.delivery_method, o.payment_status, o.delivery_fee_tyiyn, "
            "i.variant_id, i.quantity FROM orders o JOIN users u ON u.id = o.user_id "
            "JOIN order_items i ON i.order_id = o.id"
        ).fetchall()
        assert len(rows) == 2
        assert set(rows) == {
            (email, "pickup", "cash_on_delivery", 0, int(variant_id), 1) for email in BUYER_EMAILS
        }


def test_browser_e2e(tmp_path):
    """52 real product pages, responsive layouts, local media and both checkout flows."""
    products = _catalog_products()
    with sync_playwright() as playwright:
        browser = _chromium(playwright)
        try:
            with _live_server(tmp_path, products) as (
                base_url,
                media_url,
                thumbnail_url,
                product_route,
                purchase_variant,
            ):
                routes = ("/", "/catalog", product_route, "/cart", "/checkout", "/finder")
                buyer = browser.new_context(viewport={"width": 390, "height": 844})
                admin = browser.new_context(viewport={"width": 390, "height": 844})
                no_js = browser.new_context(
                    viewport={"width": 390, "height": 844}, java_script_enabled=False
                )
                screenshot_dir = os.environ.get("ELIXIR_QA_SCREENSHOTS", "").strip()
                screenshots = Path(screenshot_dir) if screenshot_dir else None
                if screenshots is not None:
                    screenshots.mkdir(parents=True, exist_ok=True)
                try:
                    buyer_page = buyer.new_page()
                    admin_page = admin.new_page()
                    no_js_page = no_js.new_page()
                    page_errors: list[str] = []
                    console_errors: list[str] = []
                    resource_errors: list[str] = []
                    for page in (buyer_page, admin_page, no_js_page):
                        page.on("pageerror", lambda err: page_errors.append(str(err)))
                        page.on(
                            "console",
                            lambda msg: (
                                console_errors.append(msg.text) if msg.type == "error" else None
                            ),
                        )
                        page.on(
                            "response",
                            lambda response: (
                                resource_errors.append(f"{response.status} {response.url}")
                                if response.status >= 400
                                and urlsplit(response.url).netloc == urlsplit(base_url).netloc
                                else None
                            ),
                        )
                    _login(buyer_page, base_url, BUYER_EMAILS[0], BUYER_PASSWORD)
                    _login(admin_page, base_url, "admin@elixir.example.test", ADMIN_PASSWORD)
                    _check_image_files(buyer, base_url, media_url, thumbnail_url)
                    _check_product_pages(buyer_page, base_url, products, media_url)
                    # Populate the cart through the real form before checking checkout layouts.
                    _add_product(buyer_page, base_url, product_route, purchase_variant)

                    for width, height in VIEWPORTS:
                        buyer_page.set_viewport_size({"width": width, "height": height})
                        admin_page.set_viewport_size({"width": width, "height": height})
                        for route in routes:
                            _check_layout(buyer_page, base_url, route, width, height)
                            if route == "/catalog":
                                cards = buyer_page.locator(".product-card__visual img")
                                assert cards.count() > 0
                                assert set(cards.evaluate_all("imgs => imgs.map(i => i.src)")) == {
                                    base_url + media_url
                                }
                            if screenshots is not None and width in (390, 1440):
                                page_name = (
                                    "home" if route == "/" else route.strip("/").replace("/", "-")
                                )
                                buyer_page.screenshot(
                                    path=str(screenshots / f"assets-{width}-{page_name}.png")
                                )
                        _check_layout(admin_page, base_url, "/admin", width, height)
                        if screenshots is not None and width in (390, 1440):
                            admin_page.screenshot(
                                path=str(screenshots / f"assets-{width}-admin.png")
                            )
                        buyer_page.goto(base_url, wait_until="load")
                        buyer_page.keyboard.press("Tab")
                        assert buyer_page.locator(".skip-link").evaluate(
                            "(link) => document.activeElement === link"
                        ), f"{width}x{height}: first Tab did not focus skip link"
                    buyer_page.goto(base_url + "/cart", wait_until="load")
                    _checkout(buyer_page, media_url, javascript=True)

                    # No JavaScript: browser-native GET filter, login and POST checkout.
                    _login(no_js_page, base_url, BUYER_EMAILS[1], BUYER_PASSWORD)
                    no_js_page.goto(base_url + "/catalog", wait_until="load")
                    if no_js_page.locator("details.catalog-sidebar").get_attribute("open") is None:
                        no_js_page.locator(".filter-mobile-trigger").click()
                    no_js_page.locator('input[name="gender"][value="female"]').check()
                    no_js_page.locator('.filter-panel button[type="submit"]').click()
                    no_js_page.wait_for_url("**/catalog?*")
                    assert "gender=female" in no_js_page.url
                    assert no_js_page.locator("h1").inner_text() == "Коллекция ароматов"
                    _add_product(no_js_page, base_url, product_route, purchase_variant)
                    _checkout(no_js_page, media_url, javascript=False)
                    _check_orders(tmp_path, purchase_variant)

                    assert not resource_errors, f"HTTP errors: {resource_errors}"
                    assert not page_errors, f"Uncaught JavaScript errors: {page_errors}"
                    assert not console_errors, f"Browser console errors: {console_errors}"
                    print(
                        "\nPlaywright PASS: 6 viewports, 42 responsive page checks,"
                        " 52 real product pages using one media asset, 10 local image URLs;"
                        " 0 HTTP errors, 0 JS/console errors, 0 image failures,"
                        " 0 horizontal overflow; buyer/admin and JS/no-JS checkout."
                    )
                finally:
                    buyer.close()
                    admin.close()
                    no_js.close()
        finally:
            browser.close()
