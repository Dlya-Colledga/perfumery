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

import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from scripts.seed import SCENTS

ROOT = Path(__file__).resolve().parents[1]
VIEWPORTS = ((360, 800), (390, 844), (768, 1024), (1024, 768), (1440, 900), (1920, 1080))
PRODUCT_ROUTE = "/product/elune-brume-argent"
ROUTES = ("/", "/catalog", PRODUCT_ROUTE, "/cart", "/checkout", "/finder")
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


@contextmanager
def _live_server(tmp_path: Path):
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'browser-e2e.sqlite'}",
            "MEDIA_ROOT": str(tmp_path / "media"),
            "BACKUP_ROOT": str(tmp_path / "backups"),
            "ENVIRONMENT": "test",
            "DEBUG": "false",
            "SECURE_COOKIES": "false",
            "SESSION_SECRET": secrets.token_hex(32),
            "ELIXIR_DEMO_PASSWORD": BUYER_PASSWORD,
            "ELIXIR_ADMIN_EMAIL": "admin@elixir.example.test",
            "ELIXIR_ADMIN_PASSWORD": ADMIN_PASSWORD,
        }
    )
    _run_command([sys.executable, "-m", "alembic", "upgrade", "head"], env)
    _run_command([sys.executable, "-m", "scripts.seed"], env)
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
        yield base_url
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


def _check_static_files(context, base_url: str) -> None:
    slugs = [line.split("|")[1] for line in SCENTS.splitlines()]
    assert len(slugs) == len(set(slugs)) == 52
    paths = [f"/static/images/products/{slug}.webp" for slug in slugs]
    paths.extend(
        [
            "/static/images/hero-editorial.webp",
            "/static/images/ritual.webp",
            "/static/images/gift-editorial.webp",
            "/static/images/categories/women.webp",
            "/static/images/categories/men.webp",
            "/static/images/categories/unisex.webp",
            "/static/images/favicon.svg",
        ]
    )
    assert len(paths) == 59
    for path in paths:
        response = context.request.get(base_url + path)
        assert response.status == 200, f"Image request failed: {path} HTTP {response.status}"
        assert response.headers["content-type"].startswith("image/"), path
        assert response.body(), f"Empty image: {path}"


def _buy_product(page, base_url: str, *, javascript: bool) -> None:
    page.goto(base_url + PRODUCT_ROUTE, wait_until="load")
    assert page.locator('select[name="variant_id"] option:not([disabled])').count() >= 1
    page.locator('form.product-purchase button[type="submit"]').click()
    page.wait_for_url("**/cart")
    assert page.locator(".cart-item").count() >= 1
    page.get_by_role("link", name="Оформить заказ").click()
    page.wait_for_url("**/checkout")
    assert page.locator('input[name="checkout_quote"]').input_value()
    assert page.locator('input[name="idempotency_key"]').input_value()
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


def test_browser_e2e(tmp_path):
    """42 real pages and 59 images, plus JS and no-JS form flows."""
    with sync_playwright() as playwright:
        browser = _chromium(playwright)
        try:
            with _live_server(tmp_path) as base_url:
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
                                and urlsplit(response.url).path.startswith("/static/")
                                else None
                            ),
                        )
                    _login(buyer_page, base_url, "anna@example.test", BUYER_PASSWORD)
                    _login(admin_page, base_url, "admin@elixir.example.test", ADMIN_PASSWORD)
                    _check_static_files(buyer, base_url)

                    for width, height in VIEWPORTS:
                        buyer_page.set_viewport_size({"width": width, "height": height})
                        admin_page.set_viewport_size({"width": width, "height": height})
                        for route in ROUTES:
                            _check_layout(buyer_page, base_url, route, width, height)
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
                    _buy_product(buyer_page, base_url, javascript=True)

                    # No JavaScript: browser-native GET filter, login and POST checkout.
                    _login(no_js_page, base_url, "timur@example.test", BUYER_PASSWORD)
                    no_js_page.goto(base_url + "/catalog", wait_until="load")
                    if no_js_page.locator("details.catalog-sidebar").get_attribute("open") is None:
                        no_js_page.locator(".filter-mobile-trigger").click()
                    no_js_page.locator('input[name="gender"][value="female"]').check()
                    no_js_page.locator('.filter-panel button[type="submit"]').click()
                    no_js_page.wait_for_url("**/catalog?*")
                    assert "gender=female" in no_js_page.url
                    assert no_js_page.locator("h1").inner_text() == "Коллекция ароматов"
                    _buy_product(no_js_page, base_url, javascript=False)

                    assert not resource_errors, f"HTTP static-resource errors: {resource_errors}"
                    assert not page_errors, f"Uncaught JavaScript errors: {page_errors}"
                    assert not console_errors, f"Browser console errors: {console_errors}"
                    print(
                        "\nPlaywright PASS: 6 viewports, 42 pages, 59 local images;"
                        " 0 HTTP static errors, 0 JS/console errors, 0 image failures,"
                        " 0 horizontal overflow; buyer/admin and JS/no-JS checkout."
                    )
                finally:
                    buyer.close()
                    admin.close()
                    no_js.close()
        finally:
            browser.close()
