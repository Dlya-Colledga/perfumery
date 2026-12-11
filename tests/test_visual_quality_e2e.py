"""Seven-viewport storefront and administration visual smoke audit.

Uses the same disposable fixture, browser and account isolation as test_browser_e2e.
Run with ELIXIR_VISUAL_SCREENSHOTS=.qa-worker-visual and
``uv run pytest -q tests/test_visual_quality_e2e.py``.
"""

from __future__ import annotations

import os
from pathlib import Path

from playwright.sync_api import sync_playwright

from tests.test_admin_browser_e2e import ADMIN_PAGES
from tests.test_browser_e2e import (
    ADMIN_PASSWORD,
    BUYER_PASSWORD,
    _add_product,
    _catalog_products,
    _checkout,
    _chromium,
    _live_server,
    _login,
)

VIEWPORTS = (
    (360, 800),
    (390, 844),
    (768, 1024),
    (1024, 768),
    (1366, 768),
    (1440, 900),
    (1920, 1080),
)


def _check_page(page, url: str, viewport: tuple[int, int], expected_status: int = 200):
    width, height = viewport
    page.set_viewport_size({"width": width, "height": height})
    response = page.goto(url, wait_until="load")
    assert response is not None and response.status == expected_status, (
        f"{viewport} {url}: HTTP {response.status if response else 'no response'}"
    )
    page.evaluate(
        """async () => {
            await Promise.all([...document.images].map(async img => {
                img.loading = 'eager';
                try { await img.decode(); } catch {}
            }));
            window.scrollTo(0, document.body.scrollHeight);
        }"""
    )
    metrics = page.evaluate(
        """() => ({
            horizontalOverflow: document.documentElement.scrollWidth -
                document.documentElement.clientWidth,
            missingImages: [...document.images]
                .filter(img => !img.complete || img.naturalWidth === 0)
                .map(img => img.currentSrc || img.src),
            oversizedElements: [...document.body.querySelectorAll('*')]
                .filter(el => {
                    const rect = el.getBoundingClientRect();
                    const style = getComputedStyle(el);
                    return style.position !== 'fixed' && rect.width > 0 &&
                        (rect.right > innerWidth + 2 || rect.left < -2);
                }).slice(0,8).map(el => `${el.tagName.toLowerCase()}.${el.className}`)
        })"""
    )
    assert metrics["horizontalOverflow"] <= 1, f"{viewport} {url}: {metrics}"
    assert not metrics["missingImages"], f"{viewport} {url}: {metrics}"
    if "/admin" not in url:
        footer = page.locator(".site-footer")
        assert footer.count() == 1, (url, viewport)
        assert footer.locator(".footer-contacts").is_visible(), (url, viewport)
    return metrics


def test_every_page_in_seven_viewports(tmp_path):
    screenshots = os.environ.get("ELIXIR_VISUAL_SCREENSHOTS", "").strip()
    screenshot_dir = Path(screenshots) if screenshots else None
    if screenshot_dir:
        screenshot_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = _chromium(playwright)
        try:
            with _live_server(tmp_path, _catalog_products()) as (
                base,
                _media,
                _thumb,
                product_route,
                variant_id,
            ):
                customer_context = browser.new_context(viewport={"width": 390, "height": 844})
                admin_context = browser.new_context(viewport={"width": 390, "height": 844})
                guest_context = browser.new_context(viewport={"width": 390, "height": 844})
                try:
                    customer = customer_context.new_page()
                    admin = admin_context.new_page()
                    guest = guest_context.new_page()
                    page_errors: list[str] = []
                    resource_errors: list[str] = []
                    for page in (customer, admin, guest):
                        page.on("pageerror", lambda error: page_errors.append(str(error)))
                        page.on(
                            "response",
                            lambda response: (
                                resource_errors.append(f"{response.status} {response.url}")
                                if response.status >= 400
                                and response.request.resource_type
                                in ("stylesheet", "script", "image")
                                else None
                            ),
                        )
                    _login(customer, base, "anna@example.test", BUYER_PASSWORD)
                    _login(admin, base, "admin@elixir.example.test", ADMIN_PASSWORD)
                    customer.goto(base + "/brands", wait_until="load")
                    brand_links = customer.locator('a[href^="/brands/"]')
                    first_brand = (
                        brand_links.first.get_attribute("href") if brand_links.count() else None
                    )
                    customer.goto(base + "/pages", wait_until="load")
                    cms_links = customer.locator('main a[href^="/pages/"]')
                    first_page = (
                        cms_links.first.get_attribute("href") if cms_links.count() else None
                    )
                    customer.goto(base + "/collections", wait_until="load")
                    collection_links = customer.locator('main a[href^="/collections/"]')
                    first_collection = (
                        collection_links.first.get_attribute("href")
                        if collection_links.count()
                        else None
                    )
                    _add_product(customer, base, product_route, variant_id)
                    _checkout(customer, _media, javascript=True)
                    order_url = customer.url.replace(base, "")
                    order_id = order_url.rsplit("/", 1)[-1]

                    storefront = [
                        "/",
                        "/catalog",
                        product_route,
                        "/brands",
                        "/finder",
                        "/collections",
                        "/cart",
                        "/checkout",
                        "/favorites",
                        "/auth/login",
                        "/auth/register",
                        "/profile",
                        "/orders",
                        order_url,
                        "/pages",
                    ]
                    storefront += [
                        url for url in (first_brand, first_page, first_collection) if url
                    ]
                    administration = [*ADMIN_PAGES, f"/admin/orders/{order_id}"]
                    checked = 0
                    for viewport in VIEWPORTS:
                        for route in ("/auth/login", "/auth/register", "/cart", "/favorites"):
                            _check_page(guest, base + route, viewport)
                            checked += 1
                        for route in storefront:
                            _check_page(customer, base + route, viewport)
                            checked += 1
                            if (
                                screenshot_dir
                                and viewport[0] in (390, 1440)
                                and route
                                in (
                                    "/",
                                    "/catalog",
                                    product_route,
                                    order_url,
                                )
                            ):
                                name = (
                                    "home" if route == "/" else route.strip("/").replace("/", "-")
                                )
                                customer.screenshot(
                                    path=str(screenshot_dir / f"{viewport[0]}-{name}.png")
                                )
                                if route == "/":
                                    customer.locator(".site-footer").screenshot(
                                        path=str(screenshot_dir / f"{viewport[0]}-footer.png")
                                    )
                        _check_page(customer, base + "/bad-page-for-404", viewport, 404)
                        checked += 1
                        if screenshot_dir and viewport[0] in (390, 1440):
                            customer.screenshot(path=str(screenshot_dir / f"{viewport[0]}-404.png"))
                        for route in administration:
                            _check_page(admin, base + route, viewport)
                            checked += 1
                            if (
                                screenshot_dir
                                and viewport[0] in (390, 1440)
                                and route
                                in (
                                    "/admin",
                                    "/admin/products",
                                )
                            ):
                                name = "overview" if route == "/admin" else "products"
                                admin.screenshot(
                                    path=str(screenshot_dir / f"{viewport[0]}-admin-{name}.png")
                                )
                        sort_url = "/admin/products?q=&status=&brand_id=&category_id=&sort=new"
                        _check_page(admin, base + sort_url, viewport)
                        assert admin.locator('select[name="sort"]').input_value() == "new"
                        checked += 1
                        if screenshot_dir and viewport[0] in (390, 1440):
                            admin.screenshot(
                                path=str(screenshot_dir / f"{viewport[0]}-admin-sort-new.png")
                            )

                    customer.set_viewport_size({"width": 390, "height": 844})
                    customer.goto(base + "/catalog", wait_until="load")
                    customer.locator(".mobile-nav summary").click()
                    assert customer.locator(".mobile-nav__panel").is_visible()
                    customer.locator(".mobile-nav summary").click()
                    assert not customer.locator(".mobile-nav__panel").is_visible()
                    customer.set_viewport_size({"width": 1366, "height": 768})
                    _check_page(customer, base + "/catalog", (360, 800))

                    assert not page_errors, f"Browser JavaScript errors: {page_errors}"
                    assert not resource_errors, f"Broken CSS/JS/images: {resource_errors}"
                    print(f"Playwright visual audit passed: {checked} page/viewport checks")
                finally:
                    customer_context.close()
                    admin_context.close()
                    guest_context.close()
        finally:
            browser.close()
