from fastapi.testclient import TestClient

from app.main import app
from test_user_access import configure_auth, login


def test_department_access_and_account_boundaries(monkeypatch, temp_db):
    admin = configure_auth(monkeypatch, temp_db)
    login(admin, "admin", "admin-password")
    path = "/api/admin/users"
    director = admin.get("/api/auth/me").json()["id"]
    clients, ids = {}, {}
    for department, username in [("commerce", "demo_ops"), ("finance", "finance"), ("hr", "hr")]:
        result = admin.post(path, json=dict(username=username, password="staff-password", department=department))
        assert result.status_code == 200, result.text
        ids[department] = result.json()["id"]
        clients[department] = TestClient(app)
        login(clients[department], username, "staff-password")
        assert clients[department].get("/api/auth/me").json()["department"] == department

    hr, commerce, finance = (clients[x] for x in ("hr", "commerce", "finance"))
    for client in [admin, commerce, finance, hr]:
        is_admin = client is admin
        for api, permitted in [
            ("/api/commerce/overview", commerce), ("/api/finance/workspace", finance),
            (path, hr), ("/api/admin/public-chat-settings", admin),
            ("/api/dashboard", admin),
        ]:
            assert client.get(api).status_code == (200 if is_admin or client is permitted else 403), api
    assert admin.get("/api/model-profiles").status_code == 423
    assert all(c.get("/api/model-profiles").status_code == 403 for c in clients.values())
    assert hr.get(path+"?keyword=admin").json() == []
    assert all(r["role"] == "user" for r in hr.get(path).json())
    for changes in [{"password":"unsafe-password"}, {"enabled":False}, {"department":"hr"}, {"role":"user"}]:
        assert hr.put(path+"/"+director, json=changes).status_code == 403
    assert hr.delete(path+"/"+director).status_code == 403
    assert hr.put(path+"/"+ids["hr"], json={"department":"commerce"}).status_code == 403
    assert hr.post(path, json=dict(username="bad-admin", password="staff-password", role="admin", department="hr")).status_code == 403
    assert hr.put(path+"/"+ids["finance"], json={"role":"admin"}).status_code == 403
    assert hr.put(path+"/"+ids["finance"], json={"knowledgeBaseIds":[]}).status_code == 403
    assert hr.get("/api/chat/trade-inbox/conversations").status_code == 403
    assert finance.get("/api/chat/trade-inbox/conversations").status_code == 403
    assert hr.post("/api/product-tasks/main-image", json={}).status_code == 403
    assert commerce.get("/api/task-queue").status_code == 403
    assert commerce.post("/api/commerce/shops", json={}).status_code == 403
    assert commerce.get("/api/acquisition/overview").status_code == 200
    assert commerce.get("/api/support/overview").status_code == 200
    assert hr.put(path+"/"+ids["finance"], json={"department":"commerce"}).is_success
    assert finance.get("/api/finance/workspace").status_code == 401
    login(finance, "finance", "staff-password")
    assert finance.get("/api/finance/workspace").status_code == 403
    assert finance.get("/api/commerce/overview").is_success
    new = hr.post(path, json=dict(username="new-employee", password="staff-password", department="finance"))
    assert new.is_success
    key = path + "/" + new.json()["id"]
    assert hr.put(key,json=dict(enabled=False)).is_success
    assert hr.put(key,json=dict(enabled=True,password="new-password")).is_success
    assert hr.delete(key).is_success
    assert admin.get(path).is_success
    assert admin.get("/api/finance/workspace").headers["cache-control"] == "private, no-store"
