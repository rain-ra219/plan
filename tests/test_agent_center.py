from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4
import io
import urllib.error
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.database import get_conn
from tools.model_provider import breaker, service
from test_user_access import configure_auth, login
from tools.knowledge_base.service import create_knowledge_base

ROOT = "/api/admin/agents"


def setup(monkeypatch, temp_db):
    admin = configure_auth(monkeypatch, temp_db)
    login(admin, "admin", "admin-password")
    result = {}
    for team in ("finance", "commerce", "hr"):
        assert admin.post(
            "/api/admin/users",
            json=dict(username=team, department=team, password="testing-staff"),
        ).is_success
        client = TestClient(app)
        login(client, team, "testing-staff")
        result[team] = client
    return admin, result


def test_department_skills_and_revocation(monkeypatch, temp_db):
    admin, users = setup(monkeypatch, temp_db)
    data = admin.get(ROOT).json()
    assert data["fallback"] == {}
    for key, text, expected in [
        ("commerce", "查看产品001", "001-500"),
        ("finance", "应收 120.50 实收 100", "少收"),
        ("hr", "离职员工", "停用"),
    ]:
        c = users[key]
        assert c.get(ROOT).status_code == 403
        result = c.post("/api/chat/agent", json={"content": text}).json()
        assert expected in result["answer"]
        assert (
            c.get("/api/chat/access").json()["agent"]["name"]
            == data["teams"][key]["active"]["name"]
        )
        assert c.get("/api/products").status_code == (200 if key == "commerce" else 403)
    assert (
        users["finance"]
        .post("/api/chat/agent", json={"content": "账龄 2026-01-01 至 2026-02-01"})
        .json()["answer"]
        .find("31–60")
        >= 0
    )
    rule = data["teams"]["commerce"]["active"]
    rule["name"] = "店铺助理"
    for field in ("agent", "manual"):
        rule[field].remove("products")
    assert admin.put(ROOT + "/commerce/draft", json=rule).is_success
    assert users["commerce"].get("/api/products").is_success
    assert (
        admin.post(
            ROOT + "/commerce/preview", json=dict(config=rule, content="产品001")
        ).json()["tool"]
        is None
    )
    assert admin.put(ROOT + "/commerce/publish", json=rule).is_success
    assert admin.put(ROOT + "/commerce/publish", json=rule).status_code == 409
    c = users["commerce"]
    assert c.get("/api/products").status_code == 403
    assert "products" not in c.get("/api/auth/capabilities").json()
    assert all(
        t["key"] != "products" for t in c.get("/api/auth/account").json()["tools"]
    )
    assert c.post("/api/chat/agent", json={"content": "001"}).json()["tool"] is None
    old = admin.get(ROOT).json()["teams"]["commerce"]["versions"][0]
    assert admin.put(ROOT + "/commerce/publish", json=dict(old, version=2)).is_success
    assert c.get("/api/products").is_success
    assert (
        admin.put(ROOT + "/finance/publish", json=dict(old, version=1)).status_code
        == 400
    )


def test_knowledge_intersection_and_planner(monkeypatch, temp_db):
    admin, users = setup(monkeypatch, temp_db)
    with get_conn() as conn:
        kb = create_knowledge_base(conn, "fixture")["id"]
    uid = next(
        u["id"]
        for u in admin.get("/api/admin/users").json()
        if u["username"] == "finance"
    )
    assert admin.put(
        "/api/admin/users/" + uid, json={"knowledgeBaseIds": [kb]}
    ).is_success
    f = users["finance"]
    assert f.get("/api/chat/access").json()["knowledgeBaseCount"] == 1
    rule = admin.get(ROOT).json()["teams"]["finance"]["active"]
    assert admin.put(
        ROOT + "/finance/publish", json=dict(rule, bases=[], planning=True)
    ).is_success
    assert f.get("/api/chat/access").json()["knowledgeBaseCount"] == 0
    assert (
        f.post(
            "/api/chat/agent", json={"content": "工资 1234567", "planning": True}
        ).status_code
        == 400
    )
    from app import agents
    from app.routers import users as accounts

    monkeypatch.setattr(
        accounts, "public_chat_settings_dict", lambda c: dict(modelProfileId="fixture")
    )
    monkeypatch.setattr(
        agents, "get_model_profile_config_by_id", lambda *a: {"model": "fake"}
    )

    def predict(prompt, config, system):
        assert "财务" in system and "finance" in prompt and "commerce" not in prompt
        return "finance"

    monkeypatch.setattr(service, "generate_text", predict)
    assert (
        f.post(
            "/api/chat/agent", json={"content": "检查一下", "planning": True}
        ).json()["tool"]["key"]
        == "finance"
    )
    monkeypatch.setattr(service, "generate_text", lambda *a, **kw: "users")
    assert (
        f.post(
            "/api/chat/agent", json={"content": "检查一下", "planning": True}
        ).json()["tool"]
        is None
    )


def test_private_jobs(monkeypatch, temp_db):
    admin, users = setup(monkeypatch, temp_db)
    c = users["commerce"]
    result = c.post("/api/product-tasks/main-image", json={"product_name": "虚拟样品"})
    assert result.status_code == 202, result.text
    tid = result.json()["job_id"]
    assert c.get("/api/task-queue/" + tid).is_success
    assert c.get("/api/auth/my-runs").json()[0]["id"] == tid
    admin.post(
        "/api/admin/users",
        json=dict(username="peer", department="commerce", password="testing-staff"),
    )
    peer = TestClient(app)
    login(peer, "peer", "testing-staff")
    assert peer.get("/api/task-queue/" + tid).status_code == 403
    assert peer.get("/api/auth/my-runs").json() == []
    task = c.get("/api/product-tasks").json()[0]
    assert peer.get("/api/product-tasks").json() == []
    assert peer.delete("/api/product-tasks/" + task["id"]).status_code == 403


def test_only_one_probe_and_late_success(monkeypatch):
    now = [42.0]
    monkeypatch.setattr(
        breaker, "time", type("Clock", (), dict(monotonic=lambda: now[0]))
    )
    key = uuid4().hex
    with breaker.attempt(key):
        for _ in range(2):
            with pytest.raises(breaker.TemporaryFailure), breaker.attempt(key):
                raise breaker.TemporaryFailure()
    assert breaker.inspect(key)["status"] == "熔断中"
    now[0] += 30
    stop = Event()
    entered = Event()

    def probe():
        with breaker.attempt(key):
            entered.set()
            stop.wait(3)

    with ThreadPoolExecutor(2) as pool:
        pending = pool.submit(probe)
        assert entered.wait(1)
        with pytest.raises(breaker.CircuitOpen), breaker.attempt(key):
            pytest.fail()
        stop.set()
        pending.result()
    assert breaker.inspect(key)["failures"] == 0


def test_circuit_and_backup(monkeypatch):
    statuses = iter([401, 400, 429, 503, 200])
    calls = []

    class Fake:
        def open(self, req, timeout):
            calls.append(req.full_url)
            status = next(statuses)
            if status != 200:
                raise urllib.error.HTTPError(
                    req.full_url, status, "test", {}, io.BytesIO()
                )
            return io.BytesIO(b'{"choices":[{"message":{"content":"backup"}}]}')

    monkeypatch.setattr(service.urllib.request, "build_opener", lambda *a: Fake())
    config = dict(
        apiKey="fixture", model=uuid4().hex, baseUrl="https://test.invalid/v1"
    )
    for expected in [
        breaker.ModelProviderError,
        breaker.ModelProviderError,
        breaker.TemporaryFailure,
        breaker.TemporaryFailure,
        breaker.CircuitOpen,
    ]:
        with pytest.raises(expected) as err:
            service.generate_text("virtual", config)
        assert type(err.value) == expected
    assert len(calls) == 4
    config["_fallback"] = lambda: dict(
        config, profileId="alt", baseUrl="https://alt.invalid/v1", _fallback=None
    )
    assert service.generate_text("virtual", config) == "backup"
    assert len(calls) == 5 and "alt.invalid" in calls[-1]


def test_department_quota_and_document_review(monkeypatch, temp_db):
    from app.agents import attach_agent
    from app.chat_limits import chat_slot, ChatLimitError

    admin, users = setup(monkeypatch, temp_db)
    with get_conn() as conn:
        base = create_knowledge_base(conn, "approved")["id"]
    uid = users["commerce"].get("/api/auth/me").json()["id"]
    assert admin.put(
        "/api/admin/users/" + uid, json=dict(knowledgeBaseIds=[base])
    ).is_success
    config = admin.get(ROOT).json()["teams"]["commerce"]["active"]
    result = admin.put(
        ROOT + "/commerce/publish",
        json=dict(config, cloud=True, cloudBases=[base], daily=1),
    )
    assert result.is_success, result.text
    with get_conn() as conn:
        persona, guard = attach_agent(conn, uid, {}, [base])
        assert "电商运营助手" in persona
        guard()
        with chat_slot(conn, uid):
            pass
        with pytest.raises(ChatLimitError), chat_slot(conn, uid):
            pytest.fail()
        from app.catalog import save
        from app.database import now_iso

        conn.execute(
            """INSERT INTO knowledge_documents
            (id,knowledge_base_id,filename,content_type,size_bytes,storage_path,file_hash,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                "extra",
                base,
                "new.txt",
                "text/plain",
                12,
                "virtual",
                "changed",
                now_iso(),
                now_iso(),
            ),
        )
        with pytest.raises(PermissionError):
            guard()
        conn.execute("DELETE FROM knowledge_documents WHERE id='extra'")
        guard()
        save(conn, "published.commerce", dict(result.json(), approved={}))
        with pytest.raises(PermissionError):
            guard()
