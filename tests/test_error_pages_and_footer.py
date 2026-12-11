"""Branded error responses and footer rendering use isolated site settings."""

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models import Page
from app.services.site_settings import set_value
from tests.test_store_http import login


def test_missing_public_routes_render_real_404(browser):
    for path in (
        "/this-page-does-not-exist",
        "/product/missing-scent",
        "/brands/missing-brand",
        "/collections/missing-collection",
        "/pages/missing-page",
    ):
        response = browser.get(path, headers={"accept": "text/html"})
        assert response.status_code == 404, path
        assert "text/html" in response.headers["content-type"]
        assert "Этот аромат затерялся" in response.text
        assert 'href="/catalog"' in response.text
        assert 'class="site-footer"' in response.text


def test_static_and_media_missing_are_not_html(browser):
    for path in ("/static/js/not-found.js", "/static/css/missing.css", "/media/not-found.webp"):
        response = browser.get(path, headers={"accept": "text/html"})
        assert response.status_code == 404
        assert "text/html" not in response.headers.get("content-type", "")
        assert "Этот аромат затерялся" not in response.text


def test_html_and_json_error_negotiation_and_405(browser):
    response = browser.get("/missing-api", headers={"accept": "application/json"})
    assert response.status_code == 404
    assert response.json()["detail"]

    response = browser.post("/health", headers={"accept": "text/html"})
    assert response.status_code == 405
    assert "Allow" in response.headers
    assert "действие" in response.text.lower()


def test_admin_errors_remain_in_admin_shell_for_administrators(browser):
    login(browser, "admin@example.com", "Admin-Strong-2026")
    response = browser.get("/admin/unknown-section", headers={"accept": "text/html"})
    assert response.status_code == 404
    assert "admin-shell" in response.text
    assert "admin-error" in response.text


def test_permission_errors_keep_http_status(browser):
    login(browser)
    response = browser.get("/admin", headers={"accept": "text/html"})
    assert response.status_code == 403
    assert "Эта страница пока недоступна" in response.text
    assert "admin-shell" not in response.text


def test_500_does_not_expose_exception_details(isolated_db):
    @app.get("/__qa_internal_error", include_in_schema=False)
    def _test_error_endpoint():
        raise RuntimeError("SECRET TRACE DATA")

    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/__qa_internal_error", headers={"accept": "text/html"})
        assert response.status_code == 500
        assert "SECRET TRACE DATA" not in response.text
        assert "Что-то пошло не так" in response.text
    finally:
        app.router.routes[:] = [
            route
            for route in app.router.routes
            if getattr(route, "path", "") != "/__qa_internal_error"
        ]


def test_footer_skips_unfilled_contacts_and_uses_links(browser):
    with SessionLocal() as db:
        for key, content in (
            ("store.phone", "+996"),
            ("store.email", ""),
            ("store.address", ""),
            ("store.hours", ""),
            ("store.instagram", ""),
            ("store.telegram", ""),
        ):
            set_value(db, key, content)
        db.commit()
    html = browser.get("/").text
    footer = html.split('<footer class="site-footer">', 1)[-1]
    assert 'href="tel:+996"' not in footer
    assert 'href="mailto:' not in footer
    assert "Бишкек" not in footer

    with SessionLocal() as db:
        set_value(db, "store.phone", "+996 700 100 200")
        set_value(db, "store.email", "hello@example.com")
        set_value(db, "store.address", "Бишкек, Кыргызстан")
        db.commit()
    footer = browser.get("/").text.split('<footer class="site-footer">', 1)[-1]
    assert 'href="tel:+996700100200"' in footer
    assert 'href="mailto:hello@example.com"' in footer
    assert "Бишкек, Кыргызстан" in footer


def test_footer_privacy_link_only_for_published_page(browser):
    assert "Политика конфиденциальности" not in browser.get("/").text
    with SessionLocal() as db:
        page = Page(
            slug="customer-data-policy",
            title="Политика конфиденциальности",
            content="Положение о защите данных",
            status="published",
            is_published=True,
        )
        db.add(page)
        db.commit()
    footer = browser.get("/").text.split('<footer class="site-footer">', 1)[-1]
    assert footer.count('href="/pages/customer-data-policy"') == 1
    with SessionLocal() as db:
        db.query(Page).filter_by(slug="customer-data-policy").update({"status": "draft"})
        db.commit()
    footer = browser.get("/").text.split('<footer class="site-footer">', 1)[-1]
    assert 'href="/pages/customer-data-policy"' not in footer
    assert 'href="#top"' in footer
