from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_core_console_routes_are_mounted(monkeypatch, temp_db):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    client = TestClient(app)

    paths = [
        "/api/health",
        "/api/dashboard",
        "/api/workflows",
        "/api/workflow-runs",
        "/api/upload-history",
        "/api/task-logs",
        "/api/task-queue",
        "/api/leads",
        "/api/customers",
    ]

    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, path


def test_dashboard_only_reports_enabled_unhealthy_modules(monkeypatch, temp_db):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    with temp_db.get_conn() as conn:
        conn.execute("UPDATE modules SET enabled = 0, status = 'disabled' WHERE id = 'message-notifier'")
        conn.execute("UPDATE modules SET enabled = 1, status = 'failed' WHERE id = 'knowledge-base'")

        conn.execute("UPDATE modules SET enabled = 1, status = 'configured' WHERE id = 'model-provider'")

    response = TestClient(app).get("/api/dashboard")

    assert response.status_code == 200
    module_ids = {item["id"] for item in response.json()["abnormalModules"]}
    assert "knowledge-base" in module_ids
    assert "message-notifier" not in module_ids
    assert "model-provider" not in module_ids
    assert "waitingSupport" not in response.json()
    assert response.json()["todayTasks"] >= 0
