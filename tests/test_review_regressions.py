"""Regression coverage for the October resume-project review. Synthetic data only."""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient
from app import database as db
from app.auth import create_session_token, hash_password
from app.main import app
from app.mcp_client import parse_mcp_response
from app.routers.users import ensure_user_knowledge_access_schema
from app.task_queue import claim_next_task, enqueue_task
from tools.knowledge_base import service as knowledge
from tools.rag_chat import mcp_tools, service as chat
from tools.image_generate import service as image_service


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("ALLOW_LOCAL_NO_AUTH", "false")
    monkeypatch.setenv("APP_SESSION_SECRET", "synthetic-review-session-secret")
    monkeypatch.setenv("APP_LOGIN_PASSWORD_HASH", hash_password("synthetic-review-password"))
    monkeypatch.setenv("APP_COOKIE_SECURE", "false")
    monkeypatch.setattr(db, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(db, "STORAGE_DIR", tmp_path / "storage")
    monkeypatch.setattr(db, "UPLOAD_DIR", tmp_path / "storage" / "uploads")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "data" / "platform.db")
    def deny_network(*args, **kwargs):
        raise AssertionError("Networking is disabled for review probes")
    monkeypatch.setattr(urllib.request, "urlopen", deny_network)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", deny_network)
    db.init_db()
    return db


def test_revoked_secondary_kb_is_not_returned_or_reused(isolated, monkeypatch):
    private_text = "SYNTHETIC_REVOKED_KB_B_FACT"
    monkeypatch.setattr(chat, "get_model_profile_config", lambda *a: {"apiKey": "fake", "model": "fake"})
    monkeypatch.setattr(chat, "generate_text", lambda *a, **k: private_text)
    with db.get_conn() as conn:
        first = knowledge.create_knowledge_base(conn, "Allowed A")
        second = knowledge.create_knowledge_base(conn, "Revoked B")
        ensure_user_knowledge_access_schema(conn)
        now = db.now_iso()
        conn.execute("INSERT INTO users (id, username, password_hash, role, enabled, created_at, updated_at) VALUES ('reader', 'review-reader', '', 'user', 1, ?, ?)", (now, now))
        conn.executemany("INSERT INTO user_knowledge_base_access VALUES ('reader', ?, ?)", [(first["id"], now), (second["id"], now)])
        monkeypatch.setattr(chat, "search_knowledge_bases", lambda *a, **k: [{"knowledge_base_id": second["id"], "filename": "B.txt", "page": 1, "text": private_text}])
        result = chat.ask_knowledge_base(conn, first["id"], "Initial question", user_id="reader", knowledge_base_ids=[first["id"], second["id"]])
        session_id = result["session"]["id"]
        conn.execute("DELETE FROM user_knowledge_base_access WHERE user_id='reader' AND knowledge_base_id=?", (second["id"],))
    client = TestClient(app)
    client.cookies.set("plan_session", create_session_token("reader", "review-reader", "user"))
    response = client.get(f"/api/chat/sessions/{session_id}/messages")
    prompts = []
    monkeypatch.setattr(chat, "search_knowledge", lambda *a, **k: [{"knowledge_base_id": first["id"], "filename": "A.txt", "page": 1, "text": "Allowed fact"}])
    monkeypatch.setattr(chat, "generate_text", lambda prompt, **k: prompts.append(prompt) or "Allowed answer")
    with db.get_conn() as conn:
        with pytest.raises(PermissionError):
            chat.ask_knowledge_base(conn, first["id"], "Follow-up", user_id="reader", session_id=session_id, knowledge_base_ids=[first["id"]])
    assert response.status_code == 403
    assert private_text not in response.text
    assert prompts == []



def test_failed_reindex_does_not_erase_a_ready_index(isolated, monkeypatch):
    vectors = {}
    monkeypatch.setattr(knowledge, "embed_texts", lambda conn, texts: [[1.0, 0.0] for _ in texts])
    monkeypatch.setattr(knowledge, "ensure_collection", lambda *a: None)
    monkeypatch.setattr(knowledge, "delete_document_points", lambda base, collection, doc_id, **kwargs: None)
    monkeypatch.setattr(knowledge, "upsert_chunks", lambda base, coll, kb, doc, chunks, embeds: vectors.update({doc["id"]: chunks}))
    with db.get_conn() as conn:
        base = knowledge.create_knowledge_base(conn, "Review index")
        doc = knowledge.save_document(conn, base["id"], "review.txt", "text/plain", b"A previously indexed synthetic document.")
        knowledge.run_ingestion_workflow(conn, doc["id"])
        assert vectors[doc["id"]]
        knowledge.reindex_document(conn, doc["id"], "fixed_size", 400, 80)
        def fail_upsert(*args):
            raise RuntimeError("simulated vector write failure")
        monkeypatch.setattr(knowledge, "upsert_chunks", fail_upsert)
        with pytest.raises(RuntimeError, match="simulated"):
            knowledge.run_ingestion_workflow(conn, doc["id"])
        row = conn.execute("SELECT status, chunk_count FROM knowledge_documents WHERE id=?", (doc["id"],)).fetchone()
        observed = {"document_status": row["status"], "reported_chunk_count": row["chunk_count"], "actual_vector_chunks": len(vectors.get(doc["id"], []))}
    assert observed["actual_vector_chunks"] > 0 or observed["document_status"] != "ready", observed


def test_mcp_is_error_is_not_logged_as_success(isolated, monkeypatch):
    tool = {"server_id": "review_erp", "server_name": "Review ERP", "endpoint_url": "http://invalid.example/mcp", "auth_token": "", "protocol_version": "2026-07-28", "protocol_mode": "modern", "capability": "order.read", "name": "get_order", "title": "Order", "description": "Read an order", "inputSchema": {"type": "object"}}
    monkeypatch.setattr(mcp_tools, "call_tool", lambda *a, **k: {"resultType": "complete", "isError": True, "content": [{"type": "text", "text": "synthetic permission denied"}]})
    with db.get_conn() as conn:
        now = db.now_iso()
        conn.execute("INSERT INTO mcp_servers (id, name, transport, endpoint_url, enabled, status, created_at, updated_at) VALUES ('review_erp', 'Review ERP', 'http', 'http://invalid.example/mcp', 1, 'healthy', ?, ?)", (now, now))
        sources = mcp_tools.collect_mcp_sources(conn, [tool], decision={"route": "tool", "serverId": "review_erp", "toolName": "get_order", "arguments": {}}, question="Order?")
        log = conn.execute("SELECT status FROM mcp_call_logs ORDER BY id DESC LIMIT 1").fetchone()
        observed = {"log_status": log["status"], "source_status": sources[0]["status"] if sources else None}
    assert observed["log_status"] == "failed" and observed["source_status"] != "success", observed


def test_sse_message_event_can_be_parsed():
    raw = 'event: message\ndata: {"jsonrpc":"2.0","id":"review","result":{"tools":[]}}\n\n'
    assert parse_mcp_response(raw)["result"] == {"tools": []}


def test_password_reset_invalidates_old_session(isolated):
    client = TestClient(app)
    assert client.post("/api/auth/login", json={"username": "admin", "password": "synthetic-review-password"}).status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    with db.get_conn() as conn:
        conn.execute("UPDATE users SET password_hash=? WHERE id='user_admin'", (hash_password("new-synthetic-password"),))
    response = client.get("/api/auth/me")
    assert response.status_code == 401, {"http_after_password_reset": response.status_code}


def test_global_queue_limit_spans_sources(isolated, monkeypatch):
    monkeypatch.setenv("TASK_QUEUE_TOTAL_CONCURRENCY", "1")
    with db.get_conn() as conn:
        enqueue_task(conn, source="feishu_intake", source_key="review:image", workflow_id="product-main-image", payload={})
        enqueue_task(conn, source="knowledge", source_key="review:knowledge", workflow_id="knowledge-document-ingest", payload={})
        first = claim_next_task(conn, source="feishu_intake")
        second = claim_next_task(conn, source="knowledge")
        count = conn.execute("SELECT COUNT(*) FROM task_queue WHERE status='running'").fetchone()[0]
    assert first and second is None and count <= 1, {"configured_global_limit": 1, "running": count}


def test_expired_running_job_does_not_block_queue_forever(isolated):
    with db.get_conn() as conn:
        enqueue_task(conn, source="knowledge", source_key="review:old", workflow_id="knowledge-document-ingest", payload={})
        first = claim_next_task(conn, source="knowledge")
        conn.execute("UPDATE task_queue SET locked_at='2001-01-01T00:00:00+08:00', lease_expires_at='2001-01-01T00:00:00+08:00' WHERE id=?", (first["id"],))
        enqueue_task(conn, source="knowledge", source_key="review:next", workflow_id="knowledge-document-ingest", payload={})
        candidate = claim_next_task(conn, source="knowledge")
    assert candidate is not None, "A decades-old running job still occupies the only knowledge worker slot"


def test_chat_navigation_model_list_is_available_when_config_locked(isolated):
    client = TestClient(app)
    assert client.post("/api/auth/login", json={"username": "admin", "password": "synthetic-review-password"}).status_code == 200
    responses = {path: client.get(path).status_code for path in ["/api/knowledge-bases", "/api/chat/models", "/api/chat/sessions"]}
    assert all(code == 200 for code in responses.values()), responses
    assert client.get("/api/model-profiles").status_code == 423
    assert "apiKey" not in client.get("/api/chat/models").text


def test_image_download_does_not_forward_provider_key_to_other_origin(isolated, monkeypatch):
    observed = {}
    class FakeImage:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, *args):
            return b"synthetic-image-bytes"
    def capture(request, **kwargs):
        observed["url"] = request.full_url
        observed["authorization_present"] = bool(request.get_header("Authorization"))
        return FakeImage()
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", lambda self, request, **kwargs: capture(request, **kwargs))
    image_service.download_image("https://different-storage.example/image.png", api_key="synthetic-only", base_url="https://provider.example/v1")
    assert not observed["authorization_present"], observed
