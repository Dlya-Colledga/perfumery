"""Password hashing, opaque session keys and signed anonymous cookies."""

import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.settings import get_settings

SESSION_COOKIE = "elixir_session"
GUEST_COOKIE = "elixir_guest"
CSRF_COOKIE = "elixir_csrf"
SESSION_MAX_AGE = 7 * 24 * 60 * 60

_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
_RUNTIME_SECRET = secrets.token_bytes(32)


def hash_password(password: str) -> str:
    return _HASHER.hash(password)


def check_password(password: str, stored_hash: str) -> bool:
    try:
        return _HASHER.verify(stored_hash, password)
    except (VerifyMismatchError, ValueError, Exception) as exc:
        # Failed verification is deliberately indistinguishable to callers.
        if isinstance(exc, KeyboardInterrupt):
            raise
        return False


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def random_token() -> str:
    return secrets.token_urlsafe(32)


def secret_key() -> bytes:
    configured = get_settings().session_secret
    return configured.encode("utf-8") if configured else _RUNTIME_SECRET


def sign_cookie(value: str) -> str:
    expires = int(time.time()) + SESSION_MAX_AGE
    payload = f"{value}.{expires}"
    signature = hmac.new(secret_key(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def verified_cookie(signed: str | None) -> str | None:
    if not signed or not signed.isascii() or signed.count(".") != 2 or len(signed) > 350:
        return None
    value, expires_text, signature = signed.split(".", 2)
    try:
        expires = int(expires_text)
    except ValueError:
        return None
    if not value or expires < int(time.time()) or expires > int(time.time()) + SESSION_MAX_AGE:
        return None
    expected = hmac.new(secret_key(), f"{value}.{expires}".encode(), hashlib.sha256).hexdigest()
    return value if hmac.compare_digest(signature, expected) else None


def session_expiry() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=get_settings().session_hours)
