"""Create the buyer accounts and mock media for the isolated browser test."""

import os
from io import BytesIO
from pathlib import Path

from PIL import Image

MOCK_ORIGINAL = "Без названия326_20261208225424.png"
BUYER_EMAILS = ("anna@example.test", "timur@example.test")


def prepare() -> None:
    from app.core.database import SessionLocal
    from app.core.security import hash_password
    from app.core.settings import get_settings
    from app.models import User
    from app.services.media import upload

    settings = get_settings()
    # Refuse to prepare data outside the disposable browser fixture.
    root = Path(os.environ["ELIXIR_BROWSER_FIXTURE_ROOT"]).resolve()
    assert settings.environment == "test"
    assert settings.database_url == f"sqlite:///{root / 'browser-e2e.sqlite'}"
    assert settings.media_root.resolve() == root / "media"
    assert settings.backup_root.resolve() == root / "backups"
    password = os.environ["ELIXIR_BROWSER_BUYER_PASSWORD"]
    buffer = BytesIO()
    Image.new("RGB", (280, 320), "#E8DFD2").save(buffer, format="PNG")
    with SessionLocal() as db, db.begin():
        upload(db, buffer.getvalue(), MOCK_ORIGINAL, asset_type="products")
        for email, name in zip(BUYER_EMAILS, ("Анна", "Тимур"), strict=True):
            db.add(
                User(
                    email=email,
                    first_name=name,
                    last_name="Тест",
                    password_hash=hash_password(password),
                    role="customer",
                    is_active=True,
                )
            )


if __name__ == "__main__":
    prepare()
