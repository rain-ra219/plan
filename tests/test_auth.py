from __future__ import annotations

from fastapi.testclient import TestClient

from app import database as db
from app.auth import create_session_token, hash_password, session_identity, verify_password
from app.main import app


def configure_auth(monkeypatch, temp_db) -> None:
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("APP_LOGIN_USERNAME", "admin")
    monkeypatch.setenv("APP_LOGIN_PASSWORD_HASH", hash_password("correct-password", salt=b"0123456789abcdef"))
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("APP_COOKIE_SECURE", "false")
    db.init_db()


def test_password_hash_round_trip():
    encoded = hash_password("correct-password", salt=b"0123456789abcdef")

    assert verify_password("correct-password", encoded)
    assert not verify_password("wrong-password", encoded)


def test_legacy_login_redirects_to_frontend(monkeypatch, temp_db):
    configure_auth(monkeypatch, temp_db)
    client = TestClient(app, follow_redirects=False)

    response = client.get("/auth/login")

    assert response.status_code == 302
    assert response.headers["location"] == "/login"


def test_login_rejects_wrong_password(monkeypatch, temp_db):
    configure_auth(monkeypatch, temp_db)
    client = TestClient(app)

    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "wrong-password", "next": "/admin"},
    )

    assert response.status_code == 401


def test_login_cookie_returns_current_user(monkeypatch, temp_db):
    configure_auth(monkeypatch, temp_db)
    client = TestClient(app)

    login_response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "correct-password", "next": "/admin"},
    )
    me_response = client.get("/api/auth/me")

    assert login_response.status_code == 200
    assert login_response.json()["next"] == "/admin"
    assert "plan_session=" in login_response.headers["set-cookie"]
    assert me_response.json()["role"] == "admin"


def test_session_round_trip_and_expiry(monkeypatch):
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-secret")
    token = create_session_token("user_1", "reader", "user", now=100)

    assert session_identity(token, now=101) == {"id": "user_1", "username": "reader", "role": "user"}
    assert session_identity(token, now=100 + 12 * 60 * 60 + 1) is None
    assert session_identity(f"{token}changed", now=101) is None
