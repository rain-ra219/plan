from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any


COOKIE_NAME = "plan_session"
PASSWORD_SCHEME = "pbkdf2_sha256"
PASSWORD_ITERATIONS = 310_000
SESSION_TTL_SECONDS = 12 * 60 * 60


def configured_username() -> str:
    return os.getenv("APP_LOGIN_USERNAME", "admin").strip() or "admin"


def authentication_ready() -> bool:
    return bool(os.getenv("APP_LOGIN_PASSWORD_HASH", "").strip() and session_secret())


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    actual_salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        actual_salt,
        PASSWORD_ITERATIONS,
    )
    return "$".join(
        (
            PASSWORD_SCHEME,
            str(PASSWORD_ITERATIONS),
            _encode(actual_salt),
            _encode(digest),
        )
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, iterations_text, salt_text, digest_text = encoded.split("$", 3)
        if scheme != PASSWORD_SCHEME:
            return False
        iterations = int(iterations_text)
        salt = _decode(salt_text)
        expected = _decode(digest_text)
    except (TypeError, ValueError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def verify_login(username: str, password: str) -> bool:
    expected_username = configured_username()
    encoded_password = os.getenv("APP_LOGIN_PASSWORD_HASH", "").strip()
    return bool(
        encoded_password
        and hmac.compare_digest(username.strip(), expected_username)
        and verify_password(password, encoded_password)
    )


def create_session_token(username: str, *, now: int | None = None) -> str:
    current = int(time.time()) if now is None else now
    payload = {"username": username, "expiresAt": current + SESSION_TTL_SECONDS}
    encoded_payload = _encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(session_secret().encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256)
    return f"{encoded_payload}.{signature.hexdigest()}"


def verify_session_token(token: str, *, now: int | None = None) -> bool:
    try:
        encoded_payload, provided_signature = token.split(".", 1)
        expected_signature = hmac.new(
            session_secret().encode("utf-8"),
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(provided_signature, expected_signature):
            return False
        payload: dict[str, Any] = json.loads(_decode(encoded_payload))
        current = int(time.time()) if now is None else now
        return payload.get("username") == configured_username() and int(payload.get("expiresAt", 0)) > current
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
        return False


def session_secret() -> str:
    return os.getenv("APP_SESSION_SECRET", "").strip()


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
