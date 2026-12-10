import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.core.database import SessionLocal, make_engine
from app.core.settings import get_settings
from app.models import AuditLog, Brand, Category, MediaAsset, Product, User
from tests.test_store_http import login


def _data(csrf, **kwargs):
    return {
        "csrf_token": csrf,
        "name": "Новый аромат",
        "slug": "new-taxonomy",
        "description": "Описание",
        "status": "draft",
        "sort_order": "7",
        "meta_title": "SEO",
        "meta_description": "Описание поиска",
        **kwargs,
    }


def test_taxonomy_migration_preserves_existing_records(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'previous.sqlite'}"
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    config = Config("alembic.ini")
    try:
        command.upgrade(config, "bd74a12c9e30")
        engine = make_engine(url)
        with engine.begin() as db:
            db.execute(
                text(
                    "INSERT INTO brands (id,name,slug,description,logo_path) "
                    "VALUES (1,'Old','old','','/legacy.webp')"
                )
            )
            db.execute(
                text("INSERT INTO categories (id,name,slug,description) VALUES (1,'Old','old','')")
            )
            db.execute(
                text(
                    "INSERT INTO products (id,name,slug,description,brand_id,category_id,"
                    "concentration,gender,season,occasion,intensity) VALUES "
                    "(1,'Old product','old-product','',1,1,'EDP','unisex','all','daily',3)"
                )
            )
        command.upgrade(config, "head")
        with engine.begin() as db:
            assert db.execute(
                text("SELECT status,sort_order,logo_path,media_asset_id FROM brands")
            ).one() == ("published", 0, "/legacy.webp", None)
            assert db.execute(text("SELECT status,sort_order FROM categories")).one() == (
                "published",
                0,
            )
            assert db.execute(text("SELECT brand_id,category_id FROM products")).one() == (1, 1)
            assert not db.execute(text("PRAGMA foreign_key_check")).all()
            with pytest.raises(IntegrityError):
                db.execute(text("UPDATE brands SET media_asset_id=9999"))
            for table in ("brands", "categories"):
                assert any(i["column_names"] == ["status"] for i in inspect(db).get_indexes(table))
                with pytest.raises(IntegrityError):
                    db.execute(text(f"UPDATE {table} SET status='invalid'"))
        command.check(config)
        command.downgrade(config, "bd74a12c9e30")
        with engine.connect() as db:
            assert db.execute(text("SELECT logo_path FROM brands")).scalar_one() == "/legacy.webp"
            assert db.execute(text("SELECT brand_id,category_id FROM products")).one() == (1, 1)
            assert not db.execute(text("PRAGMA foreign_key_check")).all()
        command.upgrade(config, "head")
        engine.dispose()
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("kind,model", [("brands", Brand), ("categories", Category)])
def test_create_edit_archive_taxonomy(browser, kind, model):
    csrf = login(browser, "admin@example.com", "Admin-Strong-2026")
    with SessionLocal() as db:
        asset = MediaAsset(
            storage_key="ab/example.webp",
            original_name="cover.webp",
            mime_type="image/webp",
            size_bytes=100,
            width=10,
            height=10,
            checksum="a" * 64,
        )
        db.add(asset)
        db.commit()
        asset_id = asset.id
    fields = {"media_asset_id": str(asset_id)}
    if kind == "brands":
        fields.update(country="Кыргызстан", logo_media_id=str(asset_id))
    response = browser.post(
        f"/admin/{kind}/new", data=_data(csrf, **fields), follow_redirects=False
    )
    assert response.status_code == 303
    with SessionLocal() as db:
        record = db.scalar(select(model).where(model.slug == "new-taxonomy"))
        record_id = record.id
        assert (record.status, record.sort_order, record.meta_title, record.media_asset_id) == (
            "draft",
            7,
            "SEO",
            asset_id,
        )
        if kind == "brands":
            assert record.logo_media_id == asset_id
            assert record.logo_path is None
    page = browser.get(f"/admin/{kind}/{record_id}/edit")
    assert page.status_code == 200
    assert "cover.webp" in page.text
    assert (
        browser.post(
            f"/admin/{kind}/{record_id}/edit",
            data=_data(csrf, status="published", **fields),
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert (
        browser.post(
            f"/admin/{kind}/{record_id}/archive", data={"csrf_token": csrf}, follow_redirects=False
        ).status_code
        == 303
    )
    with SessionLocal() as db:
        assert db.get(model, record_id).status == "archived"
        assert db.get(model, record_id).media_asset_id == asset_id
        actions = db.scalars(select(AuditLog.action).where(AuditLog.entity_type == kind)).all()
        assert set(actions) >= {f"{kind}.create", f"{kind}.update", f"{kind}.archive"}


def test_invalid_taxonomy_and_role(browser):
    csrf = login(browser, "admin@example.com", "Admin-Strong-2026")
    assert browser.post("/admin/brands/new", data=_data(csrf, slug="test-brand")).status_code == 409
    assert (
        browser.post("/admin/brands/new", data=_data(csrf, name="АТЕЛЬЕ ТЕСТ")).status_code == 409
    )
    assert (
        browser.post("/admin/brands/new", data=_data(csrf, media_asset_id="999999")).status_code
        == 400
    )
    assert browser.post("/admin/brands/new", data=_data(csrf, slug="bad/slug")).status_code == 400
    assert browser.post("/admin/brands/new", data=_data("", slug="no-token")).status_code == 403
    assert (
        browser.post(
            "/admin/brands/1/archive", data={"csrf_token": csrf}, follow_redirects=False
        ).status_code
        == 303
    )
    with SessionLocal() as db:
        assert db.get(Product, 1).brand_id == 1
        assert db.get(Brand, 1).status == "archived"
        db.get(User, 2).admin_role = "order_manager"
        db.commit()
    assert browser.get("/admin/brands").status_code == 403
    assert browser.post("/admin/categories/new", data=_data(csrf)).status_code == 403
