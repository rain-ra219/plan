from fastapi.testclient import TestClient

from app.main import app
from test_user_access import configure_auth, login

PATH = "/api/auth/organization"
USERS = "/api/admin/users"


def setup_team(monkeypatch, temp_db):
    admin = configure_auth(monkeypatch, temp_db)
    login(admin, "admin", "admin-password")
    clients, ids = {}, {}
    for name, group in [("boss", ""), ("lead", "commerce"), ("staff", ""), ("other", "hr")]:
        result = admin.post(USERS, json=dict(username=name, password="staff-password", department=group))
        assert result.is_success, result.text
        ids[name] = result.json()["id"]
        clients[name] = TestClient(app)
        login(clients[name], name, "staff-password")
    return admin, clients, ids


def change(client, action="assign", **kwargs):
    version = client.get(PATH).json()["version"]
    return client.post(PATH, json=dict(action=action, version=version, **kwargs))


def test_directory_visibility_and_authority(monkeypatch, temp_db):
    admin, clients, ids = setup_team(monkeypatch, temp_db)
    owner, lead, staff, hr = clients.values()
    assert TestClient(app).get(PATH).status_code == 401
    base = admin.get(PATH).json()
    assert base["me"]["orgRole"] == "admin" and len(base["people"]) == 5
    assert change(admin, userId=ids["boss"], position="owner").is_success
    assert owner.get("/api/dashboard").status_code == 403
    assert change(owner, userId=ids["staff"], position="owner").status_code == 403
    assert change(owner, userId=base["me"]["id"]).status_code == 403
    assert change(admin, userId=ids["staff"], position="admin").status_code == 422
    team = change(owner, "create", name="设计部").json()
    unit = next(u["id"] for u in team["units"] if u["name"] == "设计部")
    assert change(owner, userId=ids["lead"], position="manager", unitId=unit).is_success
    assert change(admin, userId=ids["staff"], unitId=unit).is_success
    assert len(owner.get(PATH).json()["people"]) == 5
    assert {p["username"] for p in lead.get(PATH).json()["people"]} == {"lead", "staff"}
    assert len(staff.get(PATH).json()["people"]) == 1
    assert staff.get(PATH).json()["units"][0]["head"] == "lead"
    assert staff.get("/api/auth/me").json()["unitName"] == "设计部"
    assert owner.get(PATH, params={"preview": ids["staff"]}).status_code == 403
    preview = admin.get(PATH, params={"preview": ids["lead"]}).json()
    assert preview["people"] == lead.get(PATH).json()["people"]
    assert preview["tools"] == lead.get("/api/auth/capabilities").json()
    assert admin.get(PATH).json()["me"]["orgRole"] == "admin"
    assert lead.get("/api/auth/me").json()["department"] == "commerce"
    assert change(lead, "create", name="越权").status_code == 403
    assert change(staff, userId=ids["staff"], position="owner").status_code == 403
    for key in ("boss", "lead"):
        assert hr.put(USERS + "/" + ids[key], json={"password": "fake-password"}).status_code == 403
    assert change(admin, "remove", unitId=unit).status_code == 409
    assert change(admin, userId=ids["staff"], unitId=unit, position="manager").is_success
    assert lead.get("/api/auth/me").json()["orgRole"] == "employee"
    assert admin.put(USERS + "/" + ids["staff"], json={"enabled": False}).is_success
    assert staff.get(PATH).status_code == 401
    assert not lead.get(PATH).json()["units"][0]["head"]
    assert admin.get("/api/dashboard").is_success


def test_directory_versions_groups_and_cleanup(monkeypatch, temp_db):
    admin, clients, ids = setup_team(monkeypatch, temp_db)
    before = admin.get(PATH).json()
    unit = change(admin, "create", name="内容部").json()["units"][-1]["id"]
    assert admin.post(PATH, json=dict(version=before["version"], action="remove", unitId=unit)).status_code == 409
    assert change(admin, "create", name=" 内容部 ").status_code == 409
    assert change(admin, "rename", unitId=unit, name="设计").is_success
    assert change(admin, userId=ids["lead"], unitId=unit, position="manager").is_success
    assert admin.put(USERS + "/" + ids["lead"], json={"department": "finance"}).is_success
    assert clients["lead"].get(PATH).status_code == 401
    login(clients["lead"], "lead", "staff-password")
    assert clients["lead"].get(PATH).json()["me"]["unitName"] == "设计"
    assert admin.delete(USERS + "/" + ids["lead"]).is_success
    assert change(admin, "remove", unitId=unit).is_success
    assert change(admin, "remove", unitId="commerce").status_code == 409
