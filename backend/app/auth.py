from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import uuid
from typing import Any

from fastapi import HTTPException, Request


COOKIE_NAME = "plan_session"
CONFIG_ACCESS_COOKIE_NAME = "plan_config_access"
PASSWORD_SCHEME = "pbkdf2_sha256"
PASSWORD_ITERATIONS = 310_000
SESSION_TTL_SECONDS = 12 * 60 * 60
CONFIG_ACCESS_TTL_SECONDS = 30 * 60
ROLE_ADMIN = "admin"
ROLE_USER = "user"
VALID_ROLES = {ROLE_ADMIN, ROLE_USER}
BOOTSTRAP_ADMIN_ID = "user_admin"


def configured_username() -> str:
    return os.getenv("APP_LOGIN_USERNAME", "admin").strip() or "admin"


def authentication_ready(conn: sqlite3.Connection | None = None) -> bool:
    if not session_secret():
        return False
    if conn is not None:
        ensure_auth_schema(conn)
        row = conn.execute(
            "SELECT 1 FROM users WHERE enabled = 1 AND password_hash != '' LIMIT 1"
        ).fetchone()
        return row is not None
    return bool(os.getenv("APP_LOGIN_PASSWORD_HASH", "").strip())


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


def ensure_auth_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('admin', 'user')),
            enabled INTEGER NOT NULL DEFAULT 1,
            avatar TEXT NOT NULL DEFAULT '',
            last_login_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );
        """
    )
    password_hash = os.getenv("APP_LOGIN_PASSWORD_HASH", "").strip()
    now = _now_iso()
    conn.execute(
        """
        INSERT OR IGNORE INTO users (
            id, username, password_hash, role, enabled, avatar, created_at, updated_at
        ) VALUES (?, ?, ?, 'admin', 1, '', ?, ?)
        """,
        (BOOTSTRAP_ADMIN_ID, configured_username(), password_hash, now, now),
    )
    if password_hash:
        conn.execute(
            """
            UPDATE users SET username = ?, password_hash = ?, updated_at = ?
            WHERE id = ? AND password_hash = ''
            """,
            (configured_username(), password_hash, now, BOOTSTRAP_ADMIN_ID),
        )


def authenticate_user(conn: sqlite3.Connection, username: str, password: str) -> dict[str, Any] | None:
    ensure_auth_schema(conn)
    clean_username = username.strip()
    row = conn.execute(
        "SELECT * FROM users WHERE username = ? COLLATE NOCASE AND enabled = 1",
        (clean_username,),
    ).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        return None
    now = _now_iso()
    conn.execute("UPDATE users SET last_login_at = ?, updated_at = ? WHERE id = ?", (now, now, row["id"]))
    return {
        "id": str(row["id"]),
        "username": str(row["username"]),
        "role": str(row["role"]),
        "avatar": str(row["avatar"] or ""),
    }


def get_session_user(conn: sqlite3.Connection, token: str) -> dict[str, Any] | None:
    identity = session_identity(token)
    if not identity:
        return None
    ensure_auth_schema(conn)
    row = conn.execute(
        "SELECT id, username, role, enabled, avatar FROM users WHERE id = ?",
        (identity["id"],),
    ).fetchone()
    if not row or not bool(row["enabled"]):
        return None
    return {
        "id": str(row["id"]),
        "username": str(row["username"]),
        "role": str(row["role"]),
        "avatar": str(row["avatar"] or ""),
    }


def create_session_token(user_id: str, username: str, role: str, *, now: int | None = None) -> str:
    if role not in VALID_ROLES:
        raise ValueError("invalid role")
    current = int(time.time()) if now is None else now
    payload = {
        "id": user_id,
        "username": username,
        "role": role,
        "expiresAt": current + SESSION_TTL_SECONDS,
    }
    encoded_payload = _encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(session_secret().encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256)
    return f"{encoded_payload}.{signature.hexdigest()}"


def verify_session_token(token: str, *, now: int | None = None) -> bool:
    return session_identity(token, now=now) is not None


def config_password_hash(conn: sqlite3.Connection) -> str:
    ensure_auth_schema(conn)
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'config_password_hash'").fetchone()
    return str(row["value"] if row else "").strip()


def set_config_password(conn: sqlite3.Connection, password: str) -> None:
    conn.execute(
        """
        INSERT INTO app_settings (key, value, updated_at) VALUES ('config_password_hash', ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (hash_password(password), _now_iso()),
    )


def create_config_access_token(user_id: str, *, now: int | None = None) -> str:
    current = int(time.time()) if now is None else now
    payload = {"userId": user_id, "expiresAt": current + CONFIG_ACCESS_TTL_SECONDS}
    encoded_payload = _encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(
        session_secret().encode("utf-8"),
        f"config:{encoded_payload}".encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{encoded_payload}.{signature}"


def verify_config_access_token(token: str, user_id: str, *, now: int | None = None) -> bool:
    if not token or not user_id or not session_secret():
        return False
    try:
        encoded_payload, provided_signature = token.split(".", 1)
        expected_signature = hmac.new(
            session_secret().encode("utf-8"),
            f"config:{encoded_payload}".encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(provided_signature, expected_signature):
            return False
        payload: dict[str, Any] = json.loads(_decode(encoded_payload))
        current = int(time.time()) if now is None else now
        return str(payload.get("userId", "")) == user_id and int(payload.get("expiresAt", 0)) > current
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
        return False


def require_config_access(request: Request) -> None:
    user_id = getattr(request.state, "user_id", "")
    token = request.cookies.get(CONFIG_ACCESS_COOKIE_NAME, "")
    if not verify_config_access_token(token, user_id):
        raise HTTPException(status_code=423, detail="配置中心已锁定，请输入二级密码")


def session_identity(token: str, *, now: int | None = None) -> dict[str, str] | None:
    if not token or not session_secret():
        return None
    try:
        encoded_payload, provided_signature = token.split(".", 1)
        expected_signature = hmac.new(
            session_secret().encode("utf-8"),
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(provided_signature, expected_signature):
            return None
        payload: dict[str, Any] = json.loads(_decode(encoded_payload))
        current = int(time.time()) if now is None else now
        user_id = str(payload.get("id", ""))
        username = str(payload.get("username", ""))
        role = str(payload.get("role", ""))
        if not user_id or not username or role not in VALID_ROLES:
            return None
        if int(payload.get("expiresAt", 0)) <= current:
            return None
        return {"id": user_id, "username": username, "role": role}
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
        return None


def create_user_id() -> str:
    return f"user_{uuid.uuid4().hex[:12]}"


def cookie_secure() -> bool:
    return os.getenv("APP_COOKIE_SECURE", "true").strip().lower() not in {"0", "false", "no"}


def session_secret() -> str:
    return os.getenv("APP_SESSION_SECRET", "").strip()


def _now_iso() -> str:
    from .database import now_iso

    return now_iso()


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
