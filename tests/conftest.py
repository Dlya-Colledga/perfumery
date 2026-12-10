"""Integration tests always use an isolated Alembic-migrated database."""

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.core.database import SessionLocal, make_engine
from app.core.security import hash_password
from app.core.settings import get_settings
from app.main import app
from app.models import Brand, Category, FragranceFamily, Product, ProductVariant, User


@pytest.fixture(autouse=True)
def isolate_login_throttles():
    from app.routers.auth import _ATTEMPTS, _IP_ATTEMPTS, _REGISTER_ATTEMPTS

    for bucket in (_ATTEMPTS, _IP_ATTEMPTS, _REGISTER_ATTEMPTS):
        bucket.clear()
    yield
    for bucket in (_ATTEMPTS, _IP_ATTEMPTS, _REGISTER_ATTEMPTS):
        bucket.clear()


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'isolated.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path / "media"))
    monkeypatch.setenv("BACKUP_ROOT", str(tmp_path / "backups"))
    get_settings.cache_clear()
    alembic = Config("alembic.ini")
    command.upgrade(alembic, "head")
    test_engine = make_engine(db_url)
    original_bind = SessionLocal.kw["bind"]
    SessionLocal.configure(bind=test_engine)
    try:
        with SessionLocal() as db:
            db.add_all(
                [
                    Brand(id=1, name="Ателье Тест", slug="test-brand", description="Демо"),
                    Category(id=1, name="Унисекс", slug="unisex"),
                    FragranceFamily(id=1, name="Древесные", slug="woody"),
                    User(
                        id=1,
                        first_name="Покупатель",
                        last_name="Тест",
                        email="buyer@example.com",
                        password_hash=hash_password("Customer-Strong-2026"),
                        role="customer",
                        is_active=True,
                    ),
                    User(
                        id=2,
                        first_name="Админ",
                        last_name="Тест",
                        email="admin@example.com",
                        password_hash=hash_password("Admin-Strong-2026"),
                        role="admin",
                        admin_role="owner",
                        is_active=True,
                    ),
                    User(
                        id=3,
                        first_name="Другой",
                        last_name="Тест",
                        email="other@example.com",
                        password_hash=hash_password("Another-Strong-2026"),
                        role="customer",
                        is_active=True,
                    ),
                ]
            )
            db.flush()
            db.add(
                Product(
                    id=1,
                    slug="test-perfume",
                    name="Тестовая композиция",
                    description="Демо продукт для тестов",
                    brand_id=1,
                    category_id=1,
                    family_id=1,
                    gender="unisex",
                    season="winter",
                    occasion="evening",
                    intensity=4,
                    concentration="EDP",
                    is_active=True,
                    is_featured=True,
                )
            )
            db.flush()
            db.add(
                ProductVariant(
                    id=1,
                    product_id=1,
                    sku="TEST-050",
                    volume_ml=50,
                    price_tyiyn=125_000,
                    stock=2,
                    is_active=True,
                )
            )
            db.commit()
        yield test_engine
    finally:
        SessionLocal.configure(bind=original_bind)
        test_engine.dispose()
        get_settings.cache_clear()


@pytest.fixture
def browser(isolated_db):
    with TestClient(app) as client:
        yield client
