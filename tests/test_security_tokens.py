"""Signed guest cookies have an independent server-enforced lifetime."""

import hashlib
import hmac
import time

from app.core.security import secret_key, sign_cookie, verified_cookie


def test_guest_cookie_signature_and_expiry():
    fresh = sign_cookie("guest-identifier")
    assert verified_cookie(fresh) == "guest-identifier"
    assert verified_cookie(fresh + "tampered") is None

    expires = int(time.time()) - 2
    payload = f"guest-identifier.{expires}"
    signature = hmac.new(secret_key(), payload.encode(), hashlib.sha256).hexdigest()
    assert verified_cookie(f"{payload}.{signature}") is None
