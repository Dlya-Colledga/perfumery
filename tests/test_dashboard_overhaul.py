from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.database import SessionLocal
from app.models import Order, OrderItem, User
from tests.test_store_http import login


def _order(db, status, created, total):
    order = Order(
        status=status,
        created_at=created,
        customer_email="buyer@example.com",
        recipient_name="Тест",
        contact_phone="123",
        delivery_address="Тест",
        subtotal_tyiyn=total,
        total_tyiyn=total,
    )
    db.add(order)
    db.flush()
    db.add(
        OrderItem(
            order_id=order.id,
            product_name="Аромат",
            brand_name="Бренд",
            sku="TEST-050",
            volume_ml=50,
            quantity=1,
            unit_price_tyiyn=total,
            line_total_tyiyn=total,
        )
    )
    return order


def test_dashboard_period_and_zero_days(browser):
    today = datetime.now(ZoneInfo("Asia/Bishkek")).date()
    local = datetime.combine(today, datetime.min.time(), ZoneInfo("Asia/Bishkek"))
    with SessionLocal() as db:
        _order(db, "delivered", local.astimezone(UTC), 120_000)
        _order(db, "pending", local.astimezone(UTC), 900_000)
        _order(db, "delivered", (local - timedelta(days=8)).astimezone(UTC), 500_000)
        db.commit()
    login(browser, "admin@example.com", "Admin-Strong-2026")
    response = browser.get("/admin?period=7days")
    assert response.status_code == 200
    assert response.context["metrics"]["orders"] == 2
    assert response.context["metrics"]["revenue"] == 120_000
    assert response.context["metrics"]["aov"] == 120_000
    assert len(response.context["sales_by_day"]) == 7
    assert sum(amount for _, amount in response.context["sales_by_day"]) == 120_000
    assert browser.get("/admin?period=custom&start=2026-01-05&end=2026-01-01").status_code == 400


def test_search_and_role_privacy(browser):
    login(browser, "admin@example.com", "Admin-Strong-2026")
    response = browser.get("/admin/search", params={"q": "тестовая"})
    assert response.status_code == 200
    assert "/admin/products/1/edit" in response.text
    with SessionLocal() as db:
        db.get(User, 2).admin_role = "catalog_manager"
        _order(db, "pending", datetime.now(UTC), 100)
        db.commit()
    response = browser.get("/admin/search", params={"q": "buyer@example.com"})
    assert response.status_code == 200
    assert "buyer@example.com" not in str(response.context["results"])
    response = browser.get("/admin")
    assert response.status_code == 200
    assert "orders" not in response.context["metrics"]
    assert 'href="/admin/orders"' not in response.text


def test_dashboard_browser_shell(tmp_path):
    from playwright.sync_api import sync_playwright

    from tests.test_browser_e2e import (
        ADMIN_PASSWORD,
        VIEWPORTS,
        _catalog_products,
        _chromium,
        _live_server,
        _login,
    )

    with sync_playwright() as playwright:
        browser = _chromium(playwright)
        try:
            with _live_server(tmp_path, _catalog_products()) as (base_url, *_):
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                _login(page, base_url, "admin@elixir.example.test", ADMIN_PASSWORD)
                page.goto(base_url + "/admin", wait_until="networkidle")
                toggle = page.locator("[data-sidebar-toggle]")
                toggle.click()
                assert toggle.get_attribute("aria-expanded") == "false"
                page.reload(wait_until="networkidle")
                assert toggle.get_attribute("aria-expanded") == "false"
                toggle.click()
                assert toggle.get_attribute("aria-expanded") == "true"
                for width, height in VIEWPORTS:
                    page.set_viewport_size({"width": width, "height": height})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
                    notifications = page.locator(".admin-notifications summary")
                    notifications.click()
                    assert page.locator(".admin-notifications").get_attribute("open") is not None
                    page.keyboard.press("Escape")
                    assert page.locator(".admin-notifications").get_attribute("open") is None
                    if width <= 760:
                        page.locator(".admin-mobile-menu summary").click()
                        assert page.locator(".admin-mobile-menu nav").is_visible()
                        page.keyboard.press("Escape")
                page.locator("select[name=period]").select_option("30days")
                page.locator(".admin-period button").click()
                page.wait_for_url("**/admin?period=30days*")
                assert page.locator(".admin-chart-data tbody tr").count() == 30
                page.locator("#admin-search").fill("dior")
                page.locator(".admin-global-search button").click()
                page.wait_for_url("**/admin/search?q=dior")
                assert page.locator("main tbody a").count() > 0
                assert not errors
                context.close()

                context = browser.new_context(
                    viewport={"width": 360, "height": 800}, java_script_enabled=False
                )
                page = context.new_page()
                _login(page, base_url, "admin@elixir.example.test", ADMIN_PASSWORD)
                page.goto(base_url + "/admin")
                page.locator(".admin-mobile-menu summary").click()
                page.locator(".admin-mobile-menu a[href='/admin/orders']").click()
                page.wait_for_url("**/admin/orders")
                page.locator(".admin-user-menu summary").click()
                page.locator(".admin-user-menu button[type=submit]").click()
                page.wait_for_url(base_url + "/")
                assert page.goto(base_url + "/admin").status == 401
                context.close()
        finally:
            browser.close()
