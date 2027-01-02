"""Synthetic grants, version checks and operator diagnostics. No network providers."""

import json

from fastapi.testclient import TestClient
from app import catalog, operations
from app.database import get_conn, now_iso
from app.main import app
from app.routers import chat
from app.routers.users import replace_user_knowledge_base_access
from test_agent_center import setup
from test_user_access import login
from tools.knowledge_base import service, review
from tools.rag_chat.service import ensure_or_create_session, session_scope_allowed


def test_staff_ownership_and_old_citation_revocation(temp_db, monkeypatch):
    admin, staff = setup(monkeypatch, temp_db)
    assert admin.post(
        "/api/admin/users",
        json=dict(username="second", department="commerce", password="testing-staff"),
    ).is_success
    second = TestClient(app)
    login(second, "second", "testing-staff")
    with get_conn() as c:
        first = service.create_knowledge_base(c, "Products")["id"]
        other = service.create_knowledge_base(c, "Policy")["id"]
        users = {
            r["username"]: r["id"] for r in c.execute("SELECT username,id FROM users")
        }
        for name in ("commerce", "second", "hr"):
            replace_user_knowledge_base_access(c, users[name], "user", [first, other])
        uid = users["commerce"]
        session = ensure_or_create_session(c, uid, first, "Only owner", "")
        doc = service.save_document(
            c, other, "catalog.txt", "text/plain", b"sample", review_level=2
        )["id"]
        c.execute(
            "UPDATE knowledge_documents SET status='ready',active_index_version=10 WHERE id=?",
            (doc,),
        )
        review.record(
            c, doc, "test", approved=True, version=1, routes={"text": {"key": "test"}}
        )
        # A legacy citation doesn't specify a base. Resolve it from the indexed document.
        c.execute(
            """INSERT INTO chat_messages(id,session_id,user_id,role,content,sources_json,created_at)
            VALUES('demo',?,?,'assistant','fictional',?,?)""",
            (
                session["id"],
                uid,
                json.dumps([{"document_id": doc, "index_version": 10}] * 5),
                now_iso(),  # Keep the citation within the seven-day retention window.
            ),
        )
        assert session_scope_allowed(c, session, uid)
        assert not session_scope_allowed(c, session, users["second"])
    root = "/api/chat/sessions/" + session["id"]
    owner = staff["commerce"]
    assert owner.get(root + "/messages").is_success

    def denied(client):
        for response in (
            client.get(root + "/messages"),
            client.put(root, json={"title": "x"}),
            client.delete(root),
        ):
            assert response.status_code in (403, 404)
            assert "Only owner" not in response.text

    denied(second)
    denied(staff["hr"])
    with get_conn() as c:
        catalog.save(
            c, "published.commerce", dict(catalog.defaults("commerce"), bases=[first])
        )
    denied(owner)
    assert (
        owner.post("/api/chat/sessions/search", json={"q": "Only owner"}).json()[
            "items"
        ]
        == []
    )
    with get_conn() as c:
        catalog.save(c, "published.commerce", catalog.defaults("commerce"))
        assert session_scope_allowed(c, session, uid)
        replace_user_knowledge_base_access(c, uid, "user", [first])
        assert not session_scope_allowed(c, session, uid)
        replace_user_knowledge_base_access(c, uid, "user", [first, other])
        c.execute("UPDATE knowledge_documents SET index_version=2 WHERE id=?", (doc,))
        assert not session_scope_allowed(c, session, uid)
    denied(owner)


def test_review_inventory_and_redacted_events(temp_db, monkeypatch):
    admin, staff = setup(monkeypatch, temp_db)
    current = {use: {"key": use} for use in ("text", "embedding", "rerank")}
    monkeypatch.setattr(review, "routes", lambda c: current)
    with get_conn() as c:
        base = service.create_knowledge_base(c, "Samples")["id"]
        docs = [
            service.save_document(
                c, base, f"{i}.txt", "text/plain", str(i).encode(), review_level=2
            )["id"]
            for i in range(6)
        ]
        c.execute(
            "DELETE FROM app_settings WHERE key=?", ("plan.v11.review." + docs[0],)
        )
        for doc in docs[2:]:
            c.execute(
                "UPDATE knowledge_documents SET status='ready' WHERE id=?", (doc,)
            )
            review.record(c, doc, "test", approved=True, version=1, routes=current)
        review.record(c, docs[3], "test", routes={"embedding": current["embedding"]})
        review.record(c, docs[4], "test", version=2)
        c.execute(
            "UPDATE knowledge_documents SET status='failed' WHERE id=?", (docs[5],)
        )
    path = f"/api/knowledge-bases/{base}/documents"
    for employee in staff.values():
        assert employee.get(path).status_code == 403
        assert (
            employee.post(f"/api/knowledge-documents/{docs[0]}/withdraw").status_code
            == 403
        )
        assert (
            employee.post(
                f"/api/knowledge-documents/{docs[0]}/review",
                json={"level": 2, "token": "invalid"},
            ).status_code
            == 403
        )

    def individual(*args):
        raise AssertionError("document list must not query each approval separately")

    with monkeypatch.context() as m:
        m.setattr(review, "state", individual)
        rows = admin.get(path).json()
        assert all(
            "review_json" not in row and "storage_path" not in row for row in rows
        )
        by_id = {row["id"]: row["review_state"] for row in rows}
        assert [by_id[i] for i in docs] == [
            "legacy",
            "pending",
            "published",
            "indexed",
            "stale",
            "failed",
        ]
        current["text"] = {"key": "changed"}
        by_id = {row["id"]: row["review_state"] for row in admin.get(path).json()}
        assert by_id[docs[2]] == "stale" and by_id[docs[3]] == "indexed"
    bad = admin.post(
        path, files={"file": ("private.csv", b"x,x", "text/csv")}, data={"level": 2}
    ).json()
    error = admin.get(f"/api/knowledge-documents/{bad['id']}/review")
    assert error.status_code == 409 and "表头" in error.text
    events = operations.overview()["events"]
    assert events[0]["status"] == "preview-failed"
    assert "private.csv" not in json.dumps(events)
    assert "sensitive" not in service.document_failure(RuntimeError("sensitive"))[1]


def test_chat_unknown_error_does_not_echo_provider_content(temp_db, monkeypatch):
    admin, _ = setup(monkeypatch, temp_db)
    with get_conn() as c:
        base = service.create_knowledge_base(c, "Samples")["id"]

    def failed(*args, **kwargs):
        raise RuntimeError("synthetic-private-message")

    monkeypatch.setattr(chat, "ask_knowledge_base", failed)
    reply = admin.post(
        "/api/chat/messages", json={"knowledgeBaseId": base, "content": "hello"}
    )
    assert reply.status_code == 502
    assert "synthetic-private-message" not in reply.text
    assert operations.overview()["events"][0]["status"] == "502"
