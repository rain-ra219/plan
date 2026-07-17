from __future__ import annotations

from fastapi.testclient import TestClient

from app.auth import hash_password, verify_password
from app.main import app


def configure_auth(monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_TOKEN", "api-token")
    monkeypatch.setenv("APP_LOGIN_USERNAME", "admin")
    monkeypatch.setenv("APP_LOGIN_PASSWORD_HASH", hash_password("correct-password", salt=b"0123456789abcdef"))
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-secret")


def test_password_hash_round_trip():
    encoded = hash_password("correct-password", salt=b"0123456789abcdef")

    assert verify_password("correct-password", encoded)
    assert not verify_password("wrong-password", encoded)


def test_login_page_is_public(monkeypatch):
    configure_auth(monkeypatch)
    client = TestClient(app, base_url="https://testserver")

    response = client.get("/auth/login")

    assert response.status_code == 200
    assert "管理员安全登录" in response.text


def test_login_rejects_wrong_password(monkeypatch):
    configure_auth(monkeypatch)
    client = TestClient(app, base_url="https://testserver")

    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "wrong-password", "next": "/"},
    )

    assert response.status_code == 401


def test_login_cookie_passes_auth_check(monkeypatch):
    configure_auth(monkeypatch)
    client = TestClient(app, base_url="https://testserver")

    login_response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "correct-password", "next": "/dashboard"},
    )
    check_response = client.get("/api/auth/check")

    assert login_response.status_code == 200
    assert login_response.json()["next"] == "/dashboard"
    assert "plan_session=" in login_response.headers["set-cookie"]
    assert check_response.status_code == 204


def test_auth_check_redirects_to_login(monkeypatch):
    configure_auth(monkeypatch)
    client = TestClient(app, base_url="https://testserver", follow_redirects=False)

    response = client.get("/api/auth/check", headers={"X-Forwarded-Uri": "/task-logs?status=failed"})

    assert response.status_code == 302
    assert response.headers["location"].startswith("/auth/login?next=")
