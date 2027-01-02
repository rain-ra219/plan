import json
import pytest
from app.database import get_conn, now_iso
from test_agent_center import setup
from tools.knowledge_base import service, review
from tools.model_provider import service as provider, breaker

BUDGET = "/api/admin/agents/budget"


def test_release_and_budget(temp_db, monkeypatch):
    admin, users = setup(monkeypatch, temp_db)
    with get_conn() as c:
        c.execute("DELETE FROM model_profiles")
        for p in ["embedding", "rerank", "text"]:
            c.execute(
                """INSERT INTO model_profiles (id,name,purpose,base_url,api_key,model,auth_mode,provider_mode,enabled,is_default,created_at,updated_at)
                       VALUES(?,?,?,'https://example.invalid/v1','mock','virtual','bearer','chat',1,0,'2026','2026')""",
                (p, p, p),
            )
    calls = []

    def send(url, payload, *args, **kwargs):
        calls.append(url)
        return json.dumps(
            {
                "usage": {"total_tokens": 20},
                "data": [
                    {"index": i, "embedding": [1.0]}
                    for i in range(len(payload["input"]))
                ],
            }
        ).encode()

    monkeypatch.setattr(provider, "_send", send)
    for f in ["upsert_chunks", "ensure_collection", "delete_document_points"]:
        monkeypatch.setattr(service, f, lambda *a, **k: None)
    base = admin.post("/api/knowledge-bases", json={"name": "虚拟资料"}).json()["id"]
    url = f"/api/knowledge-bases/{base}/documents"
    files = {"file": ("demo.txt", b"virtual content", "text/plain")}
    assert admin.post(url, files=files, data={"level": 3}).status_code == 422
    doc = admin.post(url, files=files, data={"level": 2}).json()["id"]
    path = f"/api/knowledge-documents/{doc}"
    assert users["commerce"].get(path + "/review").status_code == 403
    assert users["commerce"].get(BUDGET).status_code == 403
    assert admin.post(url, files=files).status_code == 422
    view = admin.get(path + "/review").json()
    assert view["chunks"][0]["text"] == "virtual content"
    with get_conn() as c:
        assert not c.execute(
            "SELECT id FROM task_queue WHERE source='knowledge'"
        ).fetchone()
        with pytest.raises(ValueError):
            service.run_ingestion_workflow(c, doc)
    assert not calls
    decision = dict(token=view["token"], level=2, publish=True)
    with get_conn() as c:
        c.execute("UPDATE model_profiles SET model='changed' WHERE purpose='text'")
    assert admin.post(path + "/review", json=decision).status_code == 409
    decision.update(token=admin.get(path + "/review").json()["token"])
    assert admin.post(path + "/review", json=decision).is_success
    assert admin.post(path + "/review", json=decision).status_code == 409
    assert admin.put(BUDGET, json=dict(monthly=25, reserve=20, version=0)).is_success
    with get_conn() as c:
        assert service.run_ingestion_workflow(c, doc)["status"] == "ready"
        review.check_chat(c, [base], review.get_model_profile_config(c, "text"))
        with pytest.raises(ValueError):
            service.run_ingestion_workflow(c, doc)
    with pytest.raises(breaker.ModelProviderError, match="预算"):
        provider.post_json(
            "https://example.invalid/v1/embeddings",
            dict(input=["demo"], model="virtual"),
            "mock",
            "bearer",
        )
    assert len(calls) == 1
    bill = admin.get(BUDGET).json()
    assert bill["total"] == 20 and bill["calls"][0]["tokens"]["total_tokens"] == 20
    settle = dict(month=bill["month"], ticket=bill["calls"][0]["id"], actual=3)
    assert admin.post(BUDGET + "/settle", json=settle).json()["total"] == 3
    assert admin.post(BUDGET + "/settle", json=settle).status_code == 409
    # Simulate a pre-upgrade release whose citations must survive manual review.
    from tools.rag_chat.service import ensure_or_create_session, session_scope_allowed

    uid = admin.get("/api/auth/me").json()["id"]
    with get_conn() as c:
        version = c.execute(
            "SELECT active_index_version FROM knowledge_documents WHERE id=?", (doc,)
        ).fetchone()[0]
        chat = ensure_or_create_session(c, uid, base, "virtual", "")
        c.execute(
            """INSERT INTO chat_messages(id,session_id,user_id,role,content,sources_json,created_at)
            VALUES('msg_demo',?,?,'assistant','example',?,?)""",
            (
                chat["id"],
                uid,
                json.dumps([{"document_id": doc, "index_version": version}]),
                now_iso(),  # Keep the citation within the seven-day retention window.
            ),
        )
        c.execute("DELETE FROM app_settings WHERE key=?", ("plan.v11.review." + doc,))
        assert not session_scope_allowed(c, chat, uid)
        from tools.rag_chat.service import session_page, ask_knowledge_base

        assert session_page(c, uid, [base])["restricted"]
        assert not session_page(c, uid, [base], query="virtual").get("restricted")
        with pytest.raises(PermissionError):
            ask_knowledge_base(c, base, "virtual", user_id=uid)
        assert len(calls) == 1
    decision.update(token=admin.get(path + "/review").json()["token"])
    assert admin.post(path + "/review", json=decision).json()["status"] == "ready"
    with get_conn() as c:
        assert session_scope_allowed(c, chat, uid)
        old = service.save_document(
            c, base, "old.txt", "text/plain", b"legacy", review_level=2
        )["id"]
        c.execute("DELETE FROM app_settings WHERE key=?", ("plan.v11.review." + old,))
        c.execute(
            "UPDATE knowledge_documents SET status='ready',active_index_version=7,embedding_signature='obsolete' WHERE id=?",
            (old,),
        )
        allowed = review.check_chat(
            c, [base], review.get_model_profile_config(c, "text")
        )
        assert set(allowed) == {doc}
        with review.restrict_search(allowed):
            assert service.active_document_versions(c, base) == {doc: version}
            service.check_embedding_compatibility(c, base)
        c.execute("DELETE FROM knowledge_documents WHERE id=?", (old,))
    # Reuse a verified index without paying for it again, while disabling answers.
    decision.update(token=admin.get(path + "/review").json()["token"], publish=False)
    assert admin.post(path + "/review", json=decision).json()["status"] == "ready"
    with get_conn() as c:
        assert service.active_document_versions(c, base) == {}
        assert not session_scope_allowed(c, chat, uid)
    decision.update(token=admin.get(path + "/review").json()["token"], publish=True)
    assert admin.post(path + "/review", json=decision).json()["status"] == "ready"
    assert len(calls) == 1
    assert admin.post(path + "/withdraw").is_success
    with get_conn() as c:
        with pytest.raises(PermissionError):
            review.check(c, doc, "text", review.get_model_profile_config(c, "text"))
    assert (
        len(
            {
                breaker.identity("url", "shared", p)
                for p in ("text", "embedding", "rerank")
            }
        )
        == 3
    )


def test_queue_intervention(temp_db, monkeypatch):
    admin, users = setup(monkeypatch, temp_db)
    staff = users["commerce"]
    tid = staff.post(
        "/api/product-tasks/main-image", json={"product_name": "虚拟样品"}
    ).json()["job_id"]
    url = "/api/task-queue/" + tid + "/control?action="
    assert staff.post(url + "pause").status_code == 403
    assert admin.post(url + "pause").is_success
    assert admin.post(url + "pause").status_code == 409
    assert admin.post(url + "resume").is_success
    assert admin.post(url + "pause").is_success
    with get_conn() as c:
        c.execute("UPDATE users SET enabled=0 WHERE username='commerce'")
    assert admin.post(url + "resume").status_code == 403
    assert admin.post(url + "cancel").is_success


def test_withdraw_between_batches(temp_db, monkeypatch):
    from tools.knowledge_base import model_clients

    admin, _ = setup(monkeypatch, temp_db)
    with get_conn() as c:
        c.execute("DELETE FROM model_profiles")
        c.execute("""INSERT INTO model_profiles(id,name,purpose,base_url,api_key,model,auth_mode,provider_mode,enabled,is_default,created_at,updated_at)
        VALUES('emb','emb','embedding','https://example.invalid/v1','mock','virtual','bearer','chat',1,1,'2026','2026')""")
    base = admin.post("/api/knowledge-bases", json={"name": "虚拟批次"}).json()["id"]
    doc = admin.post(
        f"/api/knowledge-bases/{base}/documents",
        files={"file": ("demo.txt", b"abc " * 2000, "text/plain")},
        data={"level": 2, "chunk_size": 100, "chunk_overlap": 0},
    ).json()["id"]
    path = f"/api/knowledge-documents/{doc}"
    view = admin.get(path + "/review").json()
    assert len(view["chunks"]) > 32
    assert admin.post(
        path + "/review", json={"level": 2, "token": view["token"]}
    ).is_success
    calls = []

    def interrupt(url, payload, *args, **kwargs):
        calls.append(url)
        assert admin.post(path + "/withdraw").is_success
        return json.dumps(
            {
                "data": [
                    {"index": i, "embedding": [1.0]}
                    for i in range(len(payload["input"]))
                ]
            }
        ).encode()

    monkeypatch.setattr(model_clients, "post_json", interrupt)
    with get_conn() as c:
        with pytest.raises(PermissionError):
            service.run_ingestion_workflow(c, doc)
        assert (
            c.execute(
                "SELECT status FROM knowledge_documents WHERE id=?", (doc,)
            ).fetchone()[0]
            == "review"
        )
        assert len(calls) == 1


def test_unknown_cost_remains_reserved(temp_db, monkeypatch):
    admin, _ = setup(monkeypatch, temp_db)
    assert admin.put(BUDGET, json=dict(monthly=100, reserve=100, version=0)).is_success

    def timeout(*args, **kwargs):
        raise breaker.TemporaryFailure("timeout")

    monkeypatch.setattr(provider, "_send", timeout)
    with pytest.raises(breaker.TemporaryFailure):
        provider.post_json(
            "https://timeout.invalid/v1", {"model": "virtual"}, "mock", "bearer"
        )
    result = admin.get(BUDGET).json()
    assert result["total"] == 100
    assert result["calls"][0]["status"] == "unknown"
