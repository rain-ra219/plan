from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_explicit_local_no_auth_mode_allows_admin_api(monkeypatch, temp_db):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("ALLOW_LOCAL_NO_AUTH", "true")
    client = TestClient(app)

    response = client.get("/api/dashboard")

    assert response.status_code == 200


def test_admin_auth_blocks_api_without_matching_token(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "secret-token")
    client = TestClient(app)

    response = client.get("/api/dashboard")

    assert response.status_code == 401


def test_admin_auth_accepts_x_admin_token(monkeypatch, temp_db):
    monkeypatch.setenv("ADMIN_TOKEN", "secret-token")
    client = TestClient(app)

    response = client.get("/api/dashboard", headers={"X-Admin-Token": "secret-token"})

    assert response.status_code == 200


def test_admin_auth_keeps_healthcheck_public(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "secret-token")
    client = TestClient(app)

    response = client.get("/api/health")

    assert response.status_code == 200


def test_admin_auth_allows_cors_preflight(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "secret-token")
    client = TestClient(app)

    response = client.options(
        "/api/dashboard",
        headers={
            "Origin": "http://127.0.0.1:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "x-admin-token",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:3000"
