from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session


def test_cms_publication_and_dates(isolated_db):
    from app.models import Banner, Collection, Page
    from app.services.content import active_banners, published_collections, published_pages

    now = datetime.now(UTC)
    with Session(isolated_db) as db:
        db.add_all(
            [
                Banner(title="Live", placement="home", starts_at=now - timedelta(days=1)),
                Banner(title="Future", placement="home", starts_at=now + timedelta(days=1)),
                Banner(title="Expired", placement="home", ends_at=now - timedelta(days=1)),
                Collection(name="Public", slug="public", status="published"),
                Collection(name="Draft", slug="draft"),
                Page(title="Public", slug="public", status="published", is_published=True),
                Page(title="Draft", slug="draft"),
            ]
        )
        db.commit()
        assert [b.title for b in active_banners(db, "home", now)] == ["Live"]
        assert [c.slug for c in published_collections(db)] == ["public"]
        assert [p.slug for p in published_pages(db)] == ["public"]


@pytest.mark.parametrize(
    "url",
    [
        "//evil.example",
        "javascript:alert(1)",
        "/\\evil.example",
        "/%2f%2fevil.example",
        "/%252f%252fevil.example",
        "https://example.org:invalid",
        "https://user@example.org",
        "http://example.com",
    ],
)
def test_unsafe_banner_links(url):
    from app.services.content import ContentError, safe_link

    with pytest.raises(ContentError):
        safe_link(url)


def test_page_markdown_escapes_html():
    from app.services.content import render_content

    rendered = str(render_content("# Heading\n\n<script>bad()</script>\n\n**Bold**"))
    assert "<h2>Heading</h2>" in rendered
    assert "&lt;script&gt;" in rendered
    assert "<strong>Bold</strong>" in rendered


@pytest.mark.parametrize("kind", ["brands", "categories"])
def test_archived_taxonomy_hides_products(browser, kind):
    from app.core.database import SessionLocal
    from app.models import Collection, CollectionProduct, Product, ProductVariant
    from tests.test_store_http import login

    with SessionLocal() as db:
        c = Collection(name="CMS test", slug="cms-test", status="published")
        db.add(c)
        db.flush()
        db.add(CollectionProduct(collection_id=c.id, product_id=1))
        db.get(ProductVariant, 1).compare_at_price_tyiyn = 200000
        db.commit()
    csrf = login(browser, "admin@example.com", "Admin-Strong-2026")
    paths = ["/", "/catalog", "/catalog?sort=new", "/collections/cms-test", "/brands/test-brand"]
    for path in paths:
        assert "Тестовая композиция" in browser.get(path).text, path
    finder_data = {"csrf_token": csrf, "budget": "5000"}
    before = browser.post("/finder", data=finder_data)
    assert before.status_code == 200
    assert "Тестовая композиция" in before.text
    assert (
        browser.post(
            f"/admin/{kind}/1/archive", data={"csrf_token": csrf}, follow_redirects=False
        ).status_code
        == 303
    )
    for path in paths:
        assert "Тестовая композиция" not in browser.get(path).text, path
    assert browser.get("/product/test-perfume").status_code == 404
    after = browser.post("/finder", data=finder_data)
    assert after.status_code == 200
    assert "Тестовая композиция" not in after.text
    with SessionLocal() as db:
        product = db.get(Product, 1)
        assert (product.brand_id, product.category_id, product.status) == (1, 1, "published")


def test_banner_and_home_post(browser):
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models import Banner, SiteSetting
    from tests.test_store_http import login

    csrf = login(browser, "admin@example.com", "Admin-Strong-2026")
    data = {
        "csrf_token": csrf,
        "title": "CMS Hero",
        "placement": "home",
        "is_active": "on",
        "link_url": "/catalog?sort=new",
        "link_text": "View offer",
    }
    response = browser.post("/admin/content/banners/new", data=data, follow_redirects=False)
    assert response.status_code == 303
    edit = response.headers["location"]
    assert browser.get(edit).status_code == 200
    home = browser.get("/")
    assert home.status_code == 200
    assert "CMS Hero" in home.text
    assert 'href="/catalog?sort=new"' in home.text
    assert (
        browser.post(
            "/admin/content/banners/new", data={**data, "link_url": "//example.org"}
        ).status_code
        == 400
    )
    assert (
        browser.post(
            "/admin/content/home",
            data={
                "csrf_token": csrf,
                "hero_title": "Configured hero",
                "show_pages": "on",
            },
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert 'id="featured"' not in browser.get("/").text
    data.pop("is_active")
    assert browser.post(edit, data=data, follow_redirects=False).status_code == 303
    home = browser.get("/")
    assert "Configured hero" in home.text
    assert "CMS Hero" not in home.text
    with SessionLocal() as db:
        assert db.get(SiteSetting, "home.show_featured").value == "0"
        assert len(db.scalars(select(Banner)).all()) == 1


def test_published_page_http(browser):
    from tests.test_store_http import login

    csrf = login(browser, "admin@example.com", "Admin-Strong-2026")
    form = {
        "csrf_token": csrf,
        "title": "Delivery information",
        "slug": "delivery-info",
        "content": "# Delivery\n**Details**\n<div>literal HTML</div>",
        "status": "published",
    }
    response = browser.post("/admin/content/pages/new", data=form, follow_redirects=False)
    assert response.status_code == 303
    page = browser.get("/pages/delivery-info")
    assert page.status_code == 200
    assert "<strong>Details</strong>" in page.text
    assert "&lt;div&gt;literal HTML&lt;/div&gt;" in page.text
    assert "/pages/delivery-info" in browser.get("/").text
    form["status"] = "draft"
    assert (
        browser.post(response.headers["location"], data=form, follow_redirects=False).status_code
        == 303
    )
    assert browser.get("/pages/delivery-info").status_code == 404
    assert "/pages/delivery-info" not in browser.get("/").text
