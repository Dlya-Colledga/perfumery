"""Regression: an upgraded existing installation serves the storefront and icon."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.core.database import SessionLocal, make_engine
from app.main import app


def test_upgraded_schema_and_public_routes(browser):
    with SessionLocal() as db:
        assert inspect(db.connection()).has_table("site_settings")
    for url in ("/", "/catalog", "/auth/login", "/health"):
        assert browser.get(url).status_code == 200, url
    assert browser.get("/admin").status_code == 401


def test_conventional_browser_favicon_redirects_to_local_svg(browser):
    redirect = browser.get("/favicon.ico", follow_redirects=False)
    assert redirect.status_code == 307
    assert redirect.headers["location"] == "/static/images/favicon.svg"
    icon = browser.get("/favicon.ico")
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/svg+xml")


def test_unmigrated_database_fails_fast_with_upgrade_instructions(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'not-migrated.sqlite3'}")
    original_bind = SessionLocal.kw["bind"]
    SessionLocal.configure(bind=engine)
    try:
        with pytest.raises(RuntimeError, match="uv run alembic upgrade head"):
            with TestClient(app):
                pass
    finally:
        SessionLocal.configure(bind=original_bind)
        engine.dispose()
