"""Real Chromium acceptance for seller workflows and all administrative viewports.

Screenshots are stored locally only, in an ignored path:
ELIXIR_ADMIN_QA_SCREENSHOTS=.qa-admin-screenshots \
  uv run pytest -q tests/test_admin_browser_e2e.py
"""

import os
import re
from io import BytesIO
from pathlib import Path

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from tests.test_browser_e2e import (
    ADMIN_PASSWORD,
    BUYER_PASSWORD,
    VIEWPORTS,
    _add_product,
    _catalog_products,
    _checkout,
    _chromium,
    _live_server,
    _login,
)

ADMIN_PAGES = (
    "/admin",
    "/admin/products",
    "/admin/products/new",
    "/admin/products/1/edit",
    "/admin/brands",
    "/admin/categories",
    "/admin/families",
    "/admin/notes",
    "/admin/inventory",
    "/admin/inventory/1",
    "/admin/orders",
    "/admin/customers",
    "/admin/reviews",
    "/admin/media",
    "/admin/content",
    "/admin/banners",
    "/admin/collections",
    "/admin/pages",
    "/admin/catalog-csv",
    "/admin/settings",
    "/admin/settings?section=delivery",
    "/admin/settings?section=payment",
    "/admin/staff",
    "/admin/audit",
    "/admin/backups",
)


def _png(color):
    image = BytesIO()
    Image.new("RGB", (120, 160), color).save(image, format="PNG")
    return image.getvalue()


def _screenshot_dir():
    path = os.environ.get("ELIXIR_ADMIN_QA_SCREENSHOTS", "").strip()
    if not path:
        return None
    result = Path(path)
    result.mkdir(parents=True, exist_ok=True)
    return result


def test_admin_browser_full_workflow(tmp_path):
    """No fake buttons: create/edit goods, SKU, media, stock, order, banner, settings."""
    with sync_playwright() as playwright:
        browser = _chromium(playwright)
        try:
            with _live_server(tmp_path, _catalog_products()) as (
                base_url,
                _media_url,
                _thumbnail_url,
                product_route,
                purchase_variant,
            ):
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                context.grant_permissions(["clipboard-read", "clipboard-write"])
                buyer_context = browser.new_context(viewport={"width": 390, "height": 844})
                page = context.new_page()
                buyer = buyer_context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on(
                    "console",
                    lambda message: (
                        errors.append(message.text) if message.type == "error" else None
                    ),
                )
                _login(page, base_url, "admin@elixir.example.test", ADMIN_PASSWORD)
                _login(buyer, base_url, "anna@example.test", BUYER_PASSWORD)

                page.goto(base_url + "/admin/products/new")
                page.locator("#product-name").fill("Тестовый аромат ÉLIXIR")
                page.locator("#product-brand").select_option(index=1)
                page.locator("#product-category").select_option(index=1)
                page.locator("#product-desc").fill(
                    "Новый аромат для приёмочного тестирования административной панели."
                )
                page.locator("#first-sku").fill("PW-E2E-050")
                page.locator("#first-volume").fill("50")
                page.locator("#first-price").fill("2500,50")
                page.locator("#first-stock").fill("4")
                page.locator("#initial-photos").set_input_files(
                    {"name": "main.png", "mimeType": "image/png", "buffer": _png((80, 120, 160))}
                )
                page.locator("form[data-dirty-form] button[type=submit]").click()
                page.wait_for_url(re.compile(r".*/admin/products/\d+/edit\?saved=1$"))
                product_id = int(re.search(r"/products/(\d+)/edit", page.url).group(1))
                assert "Тестовый аромат" in page.locator("h1").first.inner_text()
                assert page.locator(".admin-photo-card").count() == 1
                assert page.locator(".admin-photo-card .status-published").count() == 1

                page.locator(".admin-add-sku summary").click()
                page.locator("#new-sku").fill("PW-E2E-100")
                page.locator("#new-volume").fill("100")
                page.locator("#new-price").fill("4400.90")
                page.locator("#new-stock").fill("2")
                page.locator(".admin-add-sku button[type=submit]").click()
                page.wait_for_url(f"**/admin/products/{product_id}/edit*")
                assert page.locator(".admin-sku-row").count() == 2

                page.locator("#photo-files").set_input_files(
                    {
                        "name": "secondary.png",
                        "mimeType": "image/png",
                        "buffer": _png((160, 60, 90)),
                    }
                )
                page.locator(".admin-photo-dropzone button[type=submit]").click()
                expect(page.locator(".admin-photo-card")).to_have_count(2, timeout=8000)
                expect(page.locator("[data-upload-status]")).to_contain_text(
                    "Фотографии добавлены", timeout=8000
                )
                assert f"/admin/products/{product_id}/edit" in page.url
                page.locator('form[action$="/primary"] button').first.click()
                page.wait_for_url(f"**/admin/products/{product_id}/edit*")
                assert page.locator(".admin-photo-card .status-published").count() == 1
                page.locator('form[action$="/move"] input[value="up"]').last.locator("..").locator(
                    "button"
                ).click()
                page.wait_for_url(f"**/admin/products/{product_id}/edit*")

                page.locator("#product-status").select_option("published")
                page.locator("form[data-dirty-form] button[type=submit]").click()
                page.wait_for_url(f"**/admin/products/{product_id}/edit?saved=1")
                assert page.locator(".admin-page-heading .status-published").count() == 1
                response = page.goto(base_url + "/product/testovyi-aromat-elixir")
                assert response is not None and response.status == 200
                assert page.locator("h1").first.inner_text().strip().startswith("Тестовый аромат")

                page.goto(base_url + "/admin/inventory")
                inventory_link = page.locator('a[href^="/admin/inventory/"]').first.get_attribute(
                    "href"
                )
                assert inventory_link
                page.goto(base_url + inventory_link)
                page.locator("#operation").select_option("receipt")
                page.locator("#quantity").fill("6")
                page.locator("#reason").fill("Браузерный приёмочный тест поставки")
                page.on("dialog", lambda dialog: dialog.accept())
                page.locator("button[type=submit]").last.click()
                page.wait_for_url(re.compile(r".*/admin/inventory/\d+\?saved=1$"))
                assert "Браузерный приёмочный тест поставки" in page.content()

                _add_product(buyer, base_url, product_route, purchase_variant)
                _checkout(buyer, _media_url, javascript=True)
                page.goto(base_url + "/admin/orders")
                page.locator('a[href^="/admin/orders/"]').first.click()
                assert page.locator('form[action$="/status"] select[name=status]').count() == 1
                page.locator('form[action$="/status"] select[name=status]').select_option(
                    "confirmed"
                )
                page.locator('form[action$="/status"] button').click()
                page.wait_for_url(re.compile(r".*/admin/orders/\d+$"))
                assert "Подтверждён" in page.content()

                page.goto(base_url + "/admin/media")
                assert page.locator(".media-card").count() >= 2
                page.locator(".media-card [data-copy-target]").first.click()
                expect(page.locator("#admin-announcement")).to_contain_text(
                    "Ссылка скопирована", timeout=5000
                )

                page.goto(base_url + "/admin/banners")
                page.locator('a[href="/admin/content/banners/new"]').first.click()
                page.locator("input[name=title]").fill("Праздничный выбор")
                page.locator("input[name=link_url]").fill("/catalog")
                page.locator("input[name=link_text]").fill("Смотреть ароматы")
                if page.locator("select[name=media_asset_id] option").count() > 1:
                    page.locator("select[name=media_asset_id]").select_option(index=1)
                page.locator('form[action^="/admin/content/banners/"] button').first.click()
                page.wait_for_url(re.compile(r".*/admin/content/banners/\d+/edit$"))
                page.goto(base_url + "/admin/banners")
                assert "Праздничный выбор" in page.content()
                assert "Праздничный выбор" in page.request.get(base_url + "/").text()

                page.goto(base_url + "/admin/settings?section=delivery")
                page.locator('input[name="delivery.courier_fee_tyiyn"]').fill("350.25")
                page.locator('form[action="/admin/settings/delivery"] button').click()
                page.wait_for_url("**/admin/settings?section=delivery&saved=1")
                page.locator('input[name="delivery.courier_fee_tyiyn"]').click()
                assert (
                    page.locator('input[name="delivery.courier_fee_tyiyn"]').input_value()
                    == "350.25"
                )
                assert not errors, f"Ошибки браузера: {errors}"
                context.close()
                buyer_context.close()
        finally:
            browser.close()


def test_admin_all_sections_responsive(tmp_path):
    """All main administrative pages: 360–1920px, screenshots, JS and image health."""
    screenshots = _screenshot_dir()
    with sync_playwright() as playwright:
        browser = _chromium(playwright)
        try:
            with _live_server(tmp_path, _catalog_products()) as (base_url, *_):
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()
                errors = []
                failures = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on(
                    "console",
                    lambda message: (
                        errors.append(message.text) if message.type == "error" else None
                    ),
                )
                page.on(
                    "response",
                    lambda response: (
                        failures.append(f"{response.status} {response.url}")
                        if response.status >= 400
                        and any(segment in response.url for segment in ("/static/", "/media/"))
                        else None
                    ),
                )
                _login(page, base_url, "admin@elixir.example.test", ADMIN_PASSWORD)
                for width, height in VIEWPORTS:
                    page.set_viewport_size({"width": width, "height": height})
                    for route in ADMIN_PAGES:
                        response = page.goto(base_url + route, wait_until="load")
                        assert response is not None and response.status == 200, (
                            f"{width} × {height}: {route} HTTP "
                            f"{response.status if response else 'none'}"
                        )
                        page.evaluate(
                            """async () => {
                              await Promise.all([...document.images].map(async img => {
                                img.loading = 'eager';
                                try { await img.decode(); } catch {}
                              }));
                            }"""
                        )
                        measurements = page.evaluate(
                            """() => ({
                              width: document.documentElement.scrollWidth -
                                document.documentElement.clientWidth,
                              broken: [...document.images].filter(
                                image => !image.complete || image.naturalWidth === 0
                              ).map(image => image.src)
                            })"""
                        )
                        assert measurements["width"] <= 1, (
                            f"{width} × {height}: overflow on {route}: {measurements}"
                        )
                        assert not measurements["broken"], (
                            f"{width} × {height}: broken image on {route}: {measurements}"
                        )
                        if screenshots and width in (390, 1440):
                            label = (
                                re.sub(r"[^a-z0-9]+", "-", route.lower()).strip("-") or "dashboard"
                            )
                            page.screenshot(
                                path=str(screenshots / f"admin-{width}-{label}.png"),
                                full_page=True,
                                animations="disabled",
                            )
                assert not failures, f"HTTP broken media: {failures}"
                assert not errors, f"JavaScript and console errors: {errors}"
                context.close()
        finally:
            browser.close()
