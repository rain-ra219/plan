from __future__ import annotations

from fastapi.testclient import TestClient

from app import database as db
from app.auth import hash_password
from app.main import app
from app.database import get_conn, now_iso
from tools.knowledge_base.service import create_knowledge_base


def configure_auth(monkeypatch, temp_db) -> TestClient:
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("APP_LOGIN_USERNAME", "admin")
    monkeypatch.setenv("APP_LOGIN_PASSWORD_HASH", hash_password("admin-password"))
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("APP_COOKIE_SECURE", "false")
    db.init_db()
    return TestClient(app)


def login(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": password, "next": "/chat"},
    )
    assert response.status_code == 200


def test_admin_can_create_user_and_user_cannot_open_admin_api(monkeypatch, temp_db):
    client = configure_auth(monkeypatch, temp_db)
    login(client, "admin", "admin-password")

    created = client.post(
        "/api/admin/users",
        json={"username": "reader-one", "password": "reader-password", "role": "user"},
    )
    assert created.status_code == 200
    assert created.json()["role"] == "user"

    client.post("/api/auth/logout")
    login(client, "reader-one", "reader-password")

    assert client.get("/api/chat/sessions").status_code == 200
    assert client.get("/api/dashboard").status_code == 403
    assert client.get("/api/admin/users").status_code == 403
    assert client.post("/api/auth/config-access/setup", json={"password": "reader-secret"}).status_code == 403


def test_last_enabled_admin_cannot_be_disabled(monkeypatch, temp_db):
    client = configure_auth(monkeypatch, temp_db)
    login(client, "admin", "admin-password")
    current = client.get("/api/auth/me").json()

    response = client.put(f"/api/admin/users/{current['id']}", json={"enabled": False})

    assert response.status_code == 400


def test_admin_assigns_multiple_knowledge_bases_to_user(monkeypatch, temp_db):
    client = configure_auth(monkeypatch, temp_db)
    with get_conn() as conn:
        first = create_knowledge_base(conn, "产品知识库")
        second = create_knowledge_base(conn, "售后知识库")
    login(client, "admin", "admin-password")

    created = client.post(
        "/api/admin/users",
        json={
            "username": "reader-two",
            "password": "reader-password",
            "role": "user",
            "knowledgeBaseIds": [first["id"], second["id"]],
        },
    )

    assert created.status_code == 200
    assert set(created.json()["knowledgeBaseIds"]) == {first["id"], second["id"]}
    rows = client.get("/api/admin/users").json()
    reader = next(item for item in rows if item["username"] == "reader-two")
    assert set(reader["knowledgeBaseIds"]) == {first["id"], second["id"]}


def test_invalid_knowledge_base_assignment_is_rejected(monkeypatch, temp_db):
    client = configure_auth(monkeypatch, temp_db)
    login(client, "admin", "admin-password")

    response = client.post(
        "/api/admin/users",
        json={
            "username": "reader-bad",
            "password": "reader-password",
            "role": "user",
            "knowledgeBaseIds": ["kb_missing"],
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "所选知识库不存在"


def test_employee_without_assignment_cannot_chat(monkeypatch, temp_db):
    client = configure_auth(monkeypatch, temp_db)
    login(client, "admin", "admin-password")
    created = client.post(
        "/api/admin/users",
        json={"username": "reader-none", "password": "reader-password", "role": "user"},
    )
    assert created.status_code == 200
    client.post("/api/auth/logout")
    login(client, "reader-none", "reader-password")

    access = client.get("/api/chat/access")
    response = client.post(
        "/api/chat/messages",
        json={"content": "测试", "knowledgeBaseId": "kb_attempted_override"},
    )

    assert access.status_code == 200
    assert access.json()["hasKnowledgeBaseAccess"] is False
    assert response.status_code == 403
    assert response.json()["detail"] == "管理员尚未分配知识库，请联系管理员"


def test_employee_chat_uses_only_assigned_knowledge_bases(monkeypatch, temp_db):
    from app.routers import chat as chat_router

    client = configure_auth(monkeypatch, temp_db)
    with get_conn() as conn:
        assigned = create_knowledge_base(conn, "已授权知识库")
        forbidden = create_knowledge_base(conn, "未授权知识库")
        current = now_iso()
        conn.execute(
            """
            INSERT INTO model_profiles (
                id, name, purpose, base_url, api_key, model, auth_mode, provider_mode,
                enabled, is_default, created_at, updated_at
            ) VALUES ('model_employee_test', '员工测试模型', 'text', 'https://example.com/v1',
                      'test-key', 'test-model', 'bearer', 'chat', 1, 1, ?, ?)
            """,
            (current, current),
        )
    login(client, "admin", "admin-password")
    client.put(
        "/api/admin/public-chat-settings",
        json={"modelProfileId": "model_employee_test"},
    )
    created = client.post(
        "/api/admin/users",
        json={
            "username": "reader-scope",
            "password": "reader-password",
            "role": "user",
            "knowledgeBaseIds": [assigned["id"]],
        },
    )
    assert created.status_code == 200
    captured = {}

    def fake_ask(conn, knowledge_base_id, content, **kwargs):
        captured.update({"anchor": knowledge_base_id, "scope": kwargs["knowledge_base_ids"]})
        return {
            "session": {"id": "chat_test"},
            "user_message": {"id": "msg_user"},
            "assistant_message": {"id": "msg_assistant"},
        }

    monkeypatch.setattr(chat_router, "ask_knowledge_base", fake_ask)
    client.post("/api/auth/logout")
    login(client, "reader-scope", "reader-password")

    response = client.post(
        "/api/chat/messages",
        json={"content": "测试权限", "knowledgeBaseId": forbidden["id"]},
    )

    assert response.status_code == 200
    assert captured == {"anchor": assigned["id"], "scope": [assigned["id"]]}
