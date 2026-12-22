import time
from datetime import timedelta, datetime

from fastapi.testclient import TestClient

from app.database import BEIJING_TZ, get_conn, now_iso
from app.main import app
from test_user_access import configure_auth, login

PATH = "/api/auth/account"


def test_private_usage_and_permissions(temp_db, monkeypatch):
    admin = configure_auth(monkeypatch, temp_db)
    assert admin.get(PATH).status_code == 401
    login(admin, "admin", "admin-password")
    assert admin.get(PATH).json()["role"] == "管理员"
    clients = {}
    ids = {}
    for name in ("commerce", "finance", "hr"):
        username = "member-" + name
        row = admin.post("/api/admin/users", json=dict(username=username, department=name, password="staff-test")).json()
        ids[name] = row["id"]
        client = TestClient(app)
        login(client, username, "staff-test")
        clients[name] = client
    hr, finance, commerce = (clients[k] for k in ("hr", "finance", "commerce"))
    assert hr.post(PATH + "/open/finance").status_code == 403
    assert finance.post(PATH + "/open/users").status_code == 403
    assert commerce.post(PATH + "/open/configs").status_code == 403
    assert commerce.post(PATH + "/open/commerce").is_success
    for _ in range(2):
        assert finance.post(PATH + "/open/finance").is_success
    with get_conn() as c:
        for i, name in enumerate(("finance", "hr", "hr", "finance")):
            c.execute("INSERT INTO chat_request_usage(id,user_id,created_at) VALUES (?,?,?)",
                      (str(i), ids[name], time.time() - (90000 if i == 3 else 0)))
        c.execute("UPDATE workflows SET enabled=0 WHERE id='product-main-image'")
        c.execute("INSERT INTO knowledge_bases(id,name,vector_collection,created_at,updated_at) VALUES (?,?,?,?,?)",
                  ("kb_me", "test", "me", now_iso(), now_iso()))
        for name in ("finance","hr"):
            c.execute("INSERT INTO chat_sessions(id,user_id,knowledge_base_id,title,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                      (name,ids[name],"kb_me","private-title",now_iso(),now_iso()))
            for i, days in enumerate([0, 6, 7, 0]):
                c.execute("""INSERT INTO chat_messages(id,session_id,user_id,role,content,created_at)
                             VALUES (?,?,?,?,?,?)""", (name+str(i),name,ids[name],"user" if i!=3 else "assistant",
                             "private-text",(datetime.now(BEIJING_TZ)-timedelta(days=days)).isoformat()))
    response = finance.get(PATH, params={"user_id":ids["hr"]})
    info = response.json()
    assert "no-store" in response.headers["cache-control"]
    assert info["department"] == "财务部" and info["username"] == "member-finance"
    assert info["sessions"] == 1 and info["requests"] == 1
    assert len(info["days"]) == 7 and sum(info["days"].values()) == 2
    assert "private-" not in response.text and "api_key" not in response.text
    assert [t["key"] for t in info["tools"]] == ["assistant","finance"]
    assert info["tools"][1]["opens"] == 2 and info["tools"][1]["last"]
    assert hr.get(PATH).json()["requests"] == 2
    assert [t["key"] for t in hr.get(PATH).json()["tools"]] == ["assistant","users"]
    tools = {t["key"]:t for t in commerce.get(PATH).json()["tools"]}
    assert "users" not in tools and "finance" not in tools
    assert tools["mainImage"]["state"] == "停用" and tools["commerce"]["opens"] == 1
    assert admin.get(PATH).json()["requests"] == 0
    assert admin.put("/api/admin/users/"+ids["finance"],json={"department":"hr"}).is_success
    assert finance.get(PATH).status_code == 401
    login(finance, "member-finance", "staff-test")
    assert "财务工具" not in finance.get(PATH).text
