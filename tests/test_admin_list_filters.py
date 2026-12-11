"""Regression coverage for native admin GET forms and pagination."""

import re
from datetime import datetime, timedelta
from html import unescape
from urllib.parse import parse_qs, urljoin, urlsplit

from app.core.database import SessionLocal
from app.models import Brand, Category, Product
from tests.test_store_http import login


def test_admin_blank_numeric_filters(browser):
    login(browser, "admin@example.com", "Admin-Strong-2026")
    for path in (
        "/admin/products?q=&status=&brand_id=&category_id=&sort=new",
        "/admin/inventory?product_id=&page=",
        "/admin/reviews?rating=&product_id=&page=",
        "/admin/orders?page=",
        "/admin/customers?page=bad",
        "/admin/media?page=",
        "/admin/audit?page=",
        "/admin/inventory/1?page=",
        "/admin/promos?page=",
        "/admin/products?brand_id=99999999999999999999999&category_id=bad&page=bad",
    ):
        response = browser.get(path)
        assert response.status_code == 200, (path, response.status_code)


def _catalog_ids(response):
    assert response.status_code == 200
    return [
        int(value)
        for value in re.findall(
            r'class="admin-catalog-name" href="/admin/products/(\d+)/edit"', response.text
        )
    ]


def _catalog_link(response, label):
    match = re.search(r'<a href="([^"]+)">' + re.escape(label) + r"</a>", response.text)
    assert match is not None, label
    return urljoin(str(response.url), unescape(match.group(1)))


def test_product_filters_survive_pagination_and_sort(browser):
    # Independent, deliberately different name, creation and update orders;
    # repeated timestamps and statuses also exercise the descending ID tie-break.
    rows = []
    base = datetime(2024, 1, 1)
    with SessionLocal() as db:
        db.add_all(
            [
                Brand(id=2, name="Other brand", slug="other"),
                Category(id=2, name="Other category", slug="other"),
            ]
        )
        db.flush()
        for index in range(28):
            row = {
                "id": index + 10,
                "name": f"Sample & {(index * 5) % 28:02}",
                "slug": f"sample-{index}",
                "brand_id": 1,
                "category_id": 1,
                "status": "published" if index < 24 else ("draft" if index < 26 else "archived"),
                "created_at": base + timedelta(days=index % 7),
                "updated_at": base + timedelta(days=10 + (index * 3) % 8),
            }
            rows.append(row)
            db.add(Product(**row))
        # Each decoy violates exactly one active filter. A combined decoy would
        # let a broken brand or category filter pass unnoticed.
        for product_id, name, brand_id, category_id in (
            (100, "Sample & wrong brand", 2, 1),
            (101, "Sample & wrong category", 1, 2),
            (102, "Unrelated product", 1, 1),
        ):
            db.add(
                Product(
                    id=product_id,
                    name=name,
                    slug=f"decoy-{product_id}",
                    brand_id=brand_id,
                    category_id=category_id,
                    status="published",
                    created_at=base,
                    updated_at=base + timedelta(days=100),
                )
            )
        db.commit()
    login(browser, "admin@example.com", "Admin-Strong-2026")
    keys = {
        "updated": lambda row: (-row["updated_at"].timestamp(), -row["id"]),
        "new": lambda row: (-row["created_at"].timestamp(), -row["id"]),
        "name": lambda row: (row["name"], -row["id"]),
        "status": lambda row: (row["status"], -row["id"]),
    }
    for sort, status in [(sort, "published") for sort in keys] + [("status", "")]:
        params = {
            "q": "Sample &",
            "status": status,
            "brand_id": "1",
            "category_id": "1",
            "sort": sort,
        }
        expected = [
            row["id"]
            for row in sorted(
                (row for row in rows if not status or row["status"] == status), key=keys[sort]
            )
        ]
        first = browser.get("/admin/products", params=params)
        assert _catalog_ids(first) == expected[:20], (sort, status)
        assert f'value="{sort}" selected' in first.text
        next_url = _catalog_link(first, "Вперёд")
        assert parse_qs(urlsplit(next_url).query, keep_blank_values=True) == {
            key: [value] for key, value in (params | {"page": "2"}).items()
        }
        second = browser.get(next_url)
        assert _catalog_ids(second) == expected[20:], (sort, status)
        back_url = _catalog_link(second, "Назад")
        assert parse_qs(urlsplit(back_url).query, keep_blank_values=True) == {
            key: [value] for key, value in (params | {"page": "1"}).items()
        }
        assert _catalog_ids(browser.get(back_url)) == expected[:20]
        assert (
            _catalog_ids(browser.get("/admin/products", params=params | {"page": "999"}))
            == expected[20:]
        )
        reset_url = _catalog_link(second, "Сбросить")
        assert urlsplit(reset_url).path == "/admin/products"
        assert not urlsplit(reset_url).query
        reset = browser.get(reset_url)
        assert {100, 101, 102}.issubset(_catalog_ids(reset))
        assert 'name="q" type="search" value=""' in reset.text
        assert 'value="updated" selected' in reset.text

    invalid = browser.get("/admin/products?sort=invalid&status=invalid&page=-1")
    assert _catalog_ids(invalid) == _catalog_ids(reset)


def test_order_date_overflow_is_client_error(browser):
    login(browser, "admin@example.com", "Admin-Strong-2026")
    assert browser.get("/admin/orders?date_to=9999-12-31").status_code == 400
