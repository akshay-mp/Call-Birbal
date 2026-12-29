from __future__ import annotations

import hashlib
import hmac
import time

SESSION_COOKIE_NAME = "birbal_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600


def derive_session_secret(explicit_secret: str, admin_key: str, passcode: str) -> str:
    if explicit_secret.strip():
        return explicit_secret.strip()
    material = f"{admin_key.strip()}:{passcode.strip()}".encode()
    return hashlib.sha256(material).hexdigest()


def create_session_token(secret: str, ttl_seconds: int = SESSION_TTL_SECONDS) -> str:
    exp = str(int(time.time()) + ttl_seconds)
    sig = hmac.new(secret.encode("utf-8"), exp.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def verify_session_token(token: str | None, secret: str) -> bool:
    if not token or not secret:
        return False
    parts = token.strip().split(".", 1)
    if len(parts) != 2:
        return False
    exp_str, sig = parts
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if int(time.time()) > exp:
        return False
    expected = hmac.new(
        secret.encode("utf-8"),
        exp_str.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, sig)
