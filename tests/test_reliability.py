from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from docx import Document

from app import mcp_client, task_queue
from app.chat_limits import ChatLimitError, chat_slot
from app.database import now_iso
from app.secrets import resolve_secret
from tools.image_generate.service import download_image
from tools.knowledge_base import service as knowledge, vector_store
from tools.knowledge_base.parsers import parse_docx
from tools.rag_chat import mcp_tools, service as chat
from tools.rag_chat.prompts import bounded_history, bounded_sources, citation_check, retrieval_query


def test_cross_origin_redirect_drops_credentials_and_same_origin_keeps_them():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append((self.path, self.headers.get("Authorization")))
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{self.server.server_port}/image")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"image")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        assert download_image(origin + "/redirect", "synthetic", origin, "bearer") == b"image"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert received == [("/redirect", "Bearer synthetic"), ("/image", None)]


def test_legacy_stateful_server_contract_and_sse_response():
    observed = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = payload["method"]
            observed.append((method, self.headers.get("Mcp-Session-Id")))
            if method == "notifications/initialized":
                self.send_response(202)
                self.end_headers()
                return
            if method != "initialize" and self.headers.get("Mcp-Session-Id") != "session-local":
                self.send_response(400)
                self.end_headers()
                return
            result = {"protocolVersion": mcp_client.LEGACY_PROTOCOL_VERSION} if method == "initialize" else {"structuredContent": {"ok": True}}
            self.send_response(200)
            self.send_header("Mcp-Session-Id", "session-local")
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b': keepalive\n\nevent: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\n')
            frame = json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": result})
            self.wfile.write(f"id: 2\nevent: message\ndata: {frame}\n\n".encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = mcp_client.call_tool(f"http://127.0.0.1:{server.server_port}", "lookup", {}, protocol_mode="legacy", protocol_version=mcp_client.LEGACY_PROTOCOL_VERSION)
        assert result["structuredContent"] == {"ok": True}
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert observed == [("initialize", None), ("notifications/initialized", "session-local"), ("tools/call", "session-local")]


def test_stale_worker_cannot_complete_recovered_task(temp_db):
    with temp_db.get_conn() as conn:
        task_queue.enqueue_task(conn, source="knowledge", source_key="recovery", workflow_id="knowledge-document-ingest", payload={}, max_attempts=3)
        old = task_queue.claim_next_task(conn)
        conn.execute("UPDATE task_queue SET lease_expires_at='2000-01-01' WHERE id=?", (old["id"],))
        new = task_queue.claim_next_task(conn)
        assert new["id"] == old["id"] and new["lease_owner"] != old["lease_owner"]
        with pytest.raises(task_queue.LeaseLostError):
            task_queue.complete_task(conn, old["id"], status="success", lease_owner=old["lease_owner"])
        assert task_queue.heartbeat_task(conn, new["id"], new["lease_owner"])


@pytest.mark.parametrize("total_limit, group_limit, expected", [(2, 3, 2), (6, 2, 2)])
def test_simultaneous_claims_respect_total_and_cross_source_group_limit(temp_db, monkeypatch, total_limit, group_limit, expected):
    monkeypatch.setenv("TASK_QUEUE_TOTAL_CONCURRENCY", str(total_limit))
    monkeypatch.setenv("TASK_QUEUE_KNOWLEDGE_CONCURRENCY", str(group_limit))
    with temp_db.get_conn() as conn:
        for index in range(12):
            task_queue.enqueue_task(conn, source="knowledge" if index % 2 else "manual",
                                    source_key=f"race-{index}", workflow_id="knowledge-document-ingest", payload={})
    gate = threading.Barrier(6)

    def claim(index):
        with temp_db.get_conn() as conn:
            gate.wait(timeout=10)
            return task_queue.claim_next_task(conn, source="knowledge" if index % 2 else "manual")

    with ThreadPoolExecutor(max_workers=6) as workers:
        claimed = [task for task in workers.map(claim, range(6)) if task]
    assert len(claimed) == expected
    assert len({task["id"] for task in claimed}) == expected
    assert len({task["lease_owner"] for task in claimed}) == expected
    with temp_db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM task_queue WHERE status='running'").fetchone()[0] == expected
        assert conn.execute("SELECT COUNT(*) FROM task_queue WHERE status='pending'").fetchone()[0] == 12 - expected


def test_ambiguous_external_job_is_not_replayed(temp_db):
    with temp_db.get_conn() as conn:
        task_queue.enqueue_task(conn, source="feishu_intake", source_key="external", workflow_id="product-main-image", payload={}, max_attempts=3)
        task = task_queue.claim_next_task(conn)
        conn.execute("UPDATE task_queue SET lease_expires_at='2000-01-01' WHERE id=?", (task["id"],))
        assert task_queue.claim_next_task(conn) is None
        assert conn.execute("SELECT status FROM task_queue WHERE id=?", (task["id"],)).fetchone()[0] == "failed"


def test_partial_new_index_failure_preserves_old_points(temp_db, monkeypatch):
    points = {}
    monkeypatch.setattr(knowledge, "embed_texts", lambda conn, texts: [[1., 0.] for _ in texts])
    monkeypatch.setattr(knowledge, "ensure_collection", lambda *a: None)
    monkeypatch.setattr(knowledge, "delete_document_points", lambda *a, **kw: points.pop(kw["version"], None))

    def upsert(base, collection, kb, document, chunks, vectors):
        points[document["index_version"]] = chunks

    monkeypatch.setattr(knowledge, "upsert_chunks", upsert)
    with temp_db.get_conn() as conn:
        kb = knowledge.create_knowledge_base(conn, "版本测试")
        doc = knowledge.save_document(conn, kb["id"], "a.txt", "text/plain", b"old evidence")
        knowledge.run_ingestion_workflow(conn, doc["id"])
        old_version = knowledge.active_document_versions(conn, kb["id"])[doc["id"]]
        knowledge.reindex_document(conn, doc["id"], "fixed_size", 400, 80)

        def partial(*args):
            upsert(*args)
            raise RuntimeError("batch 2 failed")

        monkeypatch.setattr(knowledge, "upsert_chunks", partial)
        with pytest.raises(RuntimeError):
            knowledge.run_ingestion_workflow(conn, doc["id"])
        assert knowledge.active_document_versions(conn, kb["id"])[doc["id"]] == old_version
        assert len(points) == 2 and points[old_version][0]["text"] == "old evidence"


def test_index_filter_and_dimension_validation(monkeypatch):
    captured = []
    monkeypatch.setattr(vector_store, "request_json", lambda *a, **kw: captured.append(a) or (200, {"result": []}))
    vector_store.search_chunks("local", "kb", "kb1", [1.], active_versions={"doc1": 7})
    assert captured[0][3]["filter"]["should"] == [vector_store.document_version_filter("doc1", 7)]
    monkeypatch.setattr(vector_store, "request_json", lambda *a, **kw: (200, {"result": {"config": {"params": {"vectors": {"size": 3}}}}}))
    with pytest.raises(vector_store.VectorStoreError, match="维度"):
        vector_store.ensure_collection("local", "kb", 4)


def test_continuous_index_changes_fail_explicitly_after_bounded_retries(monkeypatch):
    versions = iter([1, 2, 2, 3, 3, 4])
    calls = []
    monkeypatch.setattr(knowledge, "active_document_versions", lambda *a: {"doc": next(versions)})
    monkeypatch.setattr(knowledge, "search_chunks", lambda *a, **kw: calls.append(kw) or [])
    with pytest.raises(vector_store.VectorStoreError, match="连续更新"):
        knowledge.search_active_chunks(None, "unused", "kb", "kb", [1.], limit=5)
    assert len(calls) == 3


def test_docx_keeps_table_position(tmp_path):
    doc = Document()
    doc.add_paragraph("before")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "middle"
    doc.add_paragraph("after")
    path = tmp_path / "order.docx"
    doc.save(path)
    assert parse_docx(path)[0]["text"] == "before\nmiddle\nafter"


def test_prompt_budget_query_and_citations():
    history = [{"role": "user", "content": "香薰礼盒能退货吗"}, {"role": "assistant", "content": "长" * 10000}]
    assert "香薰礼盒" in retrieval_query("那期限呢", history)
    assert retrieval_query("ORD-001 状态", history) == "ORD-001 状态"
    assert sum(len(x["content"].encode()) for x in bounded_history(history)) <= 4000
    sources = bounded_sources([{"text": "证据" * 10000}] * 6)
    assert len(sources) == 6 and sum(len(x["text"].encode()) for x in sources) <= 14000
    assert citation_check("回答[1][7]", 2)["invalid"] == [7]


def test_model_schema_rejects_invalid_types_and_remote_refs():
    with pytest.raises(mcp_client.McpClientError):
        mcp_tools.validate_tool_arguments({"type": "object", "properties": {"n": {"type": "integer"}}}, {"n": "wrong"})
    with pytest.raises(mcp_client.McpClientError):
        mcp_tools.validate_tool_arguments({"$ref": "https://invalid.example/schema"}, {})


def test_limits_release_on_failure_and_enforce_daily_budget(temp_db, monkeypatch):
    monkeypatch.setenv("CHAT_DAILY_REQUEST_LIMIT", "1")
    with temp_db.get_conn() as conn:
        with pytest.raises(RuntimeError):
            with chat_slot(conn, "reader"):
                raise RuntimeError("failed model")
        assert conn.execute("SELECT COUNT(*) FROM chat_request_slots").fetchone()[0] == 0
        with pytest.raises(ChatLimitError, match="额度"):
            with chat_slot(conn, "reader"):
                pass


def test_secret_reference_requires_env(monkeypatch):
    monkeypatch.setenv("SYNTHETIC_PROVIDER_KEY", "local-only")
    assert resolve_secret("env:SYNTHETIC_PROVIDER_KEY") == "local-only"
    with pytest.raises(ValueError):
        resolve_secret("env:DOES_NOT_EXIST_PLAN_TEST")


def test_trace_records_usage_without_question_or_key(temp_db, monkeypatch):
    monkeypatch.setattr(chat, "search_knowledge", lambda *a, **kw: [])
    with temp_db.get_conn() as conn:
        kb = knowledge.create_knowledge_base(conn, "trace")
        result = chat.ask_knowledge_base(conn, kb["id"], "PRIVATE QUESTION", user_id="user_admin")
        trace = result["assistant_message"]["trace"]
        assert trace["total_ms"] >= 0 and trace["stages_ms"]["retrieval"] >= 0
        stored = conn.execute("SELECT summary_json FROM chat_traces").fetchone()[0]
        assert "PRIVATE QUESTION" not in stored
        assert chat.get_messages(conn, result["session"]["id"], "user_admin")[-1]["trace"]["id"] == trace["id"]


def test_manual_job_is_queued_then_worker_completes(temp_db, monkeypatch):
    from app import manual_jobs
    monkeypatch.setattr(manual_jobs, "run_workflow", lambda *a, **kw: {"rows": 3})
    with temp_db.get_conn() as conn:
        job = manual_jobs.submit_job(conn, "lead-import-to-feishu", ["sample.csv", "x"], {})
    assert manual_jobs.process_next_job()
    with temp_db.get_conn() as conn:
        row = conn.execute("SELECT * FROM task_queue WHERE id=?", (job["job_id"],)).fetchone()
        assert row["status"] == "success"
        assert json.loads(row["output_summary"]) == {"rows": 3}


def test_trace_storage_failure_preserves_saved_answer_and_original_error(temp_db, monkeypatch):
    from app import telemetry
    monkeypatch.setattr(chat, "search_knowledge", lambda *a, **kw: [])
    with temp_db.get_conn() as conn:
        kb = knowledge.create_knowledge_base(conn, "trace fault")
        if getattr(conn, "postgres", False):
            conn.raw.execute("""CREATE FUNCTION pg_temp.fail_trace() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'synthetic trace failure'; END $$""")
            conn.raw.execute("""CREATE TRIGGER reject_trace BEFORE INSERT ON chat_traces
                FOR EACH ROW EXECUTE FUNCTION pg_temp.fail_trace()""")
        else:
            conn.execute("CREATE TRIGGER reject_trace BEFORE INSERT ON chat_traces BEGIN SELECT RAISE(ABORT, 'synthetic trace failure'); END")
        result = chat.ask_knowledge_base(conn, kb["id"], "normal question", user_id="user_admin")
        assert result["assistant_message"]["trace"]["persisted"] is False
        assert len(chat.get_messages(conn, result["session"]["id"], "user_admin")) == 2
        assert telemetry._trace.get() is None
        with pytest.raises(ValueError, match="不能为空"):
            chat.ask_knowledge_base(conn, kb["id"], " ", user_id="user_admin")
        assert telemetry._trace.get() is None
        if getattr(conn, "postgres", False):
            conn.raw.execute("DROP TRIGGER reject_trace ON chat_traces")


def test_failed_tool_does_not_generate_business_answer_from_unrelated_docs(temp_db, monkeypatch):
    monkeypatch.setattr(chat, "route_question", lambda *a: {"route": "hybrid", "toolName": "lookup", "serverId": "erp", "arguments": {}})
    tool = {"server_id": "erp", "name": "lookup"}
    monkeypatch.setattr(chat, "search_knowledge", lambda *a, **kw: [{"filename": "policy.txt", "page": 1, "text": "generic policy"}])
    monkeypatch.setattr(chat, "list_chat_tools", lambda *a, **kw: [tool])
    monkeypatch.setattr(chat, "get_model_profile_config", lambda *a: {"apiKey": "synthetic", "model": "test"})
    monkeypatch.setattr(chat, "collect_mcp_sources", lambda *a, **kw: [{"filename": "MCP lookup", "page": 1, "text": "unavailable", "source_type": "mcp", "server_id": "erp", "tool_name": "lookup", "status": "failed"}])
    monkeypatch.setattr(chat, "generate_text", lambda *a, **kw: pytest.fail("must not invent a business conclusion after tool failure"))
    with temp_db.get_conn() as conn:
        kb = knowledge.create_knowledge_base(conn, "tool fault")
        result = chat.ask_knowledge_base(conn, kb["id"], "订单状态", user_id="user_admin")
        assert "业务工具查询失败" in result["assistant_message"]["content"]


def test_tool_missing_argument_resumes_same_call(temp_db, monkeypatch):
    calls = []
    tool = {"server_id": "erp", "server_name": "ERP", "name": "get_order", "title": "order", "description": "order lookup", "capability": "read", "endpoint_url": "http://unused", "protocol_version": "2026-07-28", "protocol_mode": "modern", "auth_token": "", "inputSchema": {"type": "object", "properties": {"customer": {"type": "string"}}, "required": ["customer"]}}
    monkeypatch.setattr(mcp_tools, "call_tool", lambda *a, **kw: calls.append(a) or {"structuredContent": {"found": True}})
    with temp_db.get_conn() as conn:
        kb = knowledge.create_knowledge_base(conn, "补参")
        session = chat.ensure_or_create_session(conn, "user_admin", kb["id"], "q", "")
        now = now_iso()
        conn.execute("INSERT INTO mcp_servers (id,name,transport,endpoint_url,enabled,status,created_at,updated_at) VALUES ('erp','ERP','http','http://unused',1,'healthy',?,?)", (now, now))
        decision = {"route": "tool", "toolName": "get_order", "serverId": "erp", "arguments": {}}
        first = mcp_tools.collect_mcp_sources(conn, [tool], decision=decision, question="查订单", session_id=session["id"])
        assert first[0]["status"] == "input_required" and calls == []
        second = mcp_tools.collect_mcp_sources(conn, [tool], decision=decision, session_id=session["id"], tool_inputs={"customer": "张三"})
        assert second[0]["status"] == "success" and calls[0][2] == {"customer": "张三"}
        assert conn.execute("SELECT pending_tool_json FROM chat_sessions WHERE id=?", (session["id"],)).fetchone()[0] == "{}"


def test_login_rate_limit_is_persistent(temp_db):
    from app.routers.auth import check_login_rate
    from fastapi import HTTPException
    with temp_db.get_conn() as conn:
        for _ in range(10):
            check_login_rate(conn, "synthetic-ip", "reader")
        with pytest.raises(HTTPException) as exc:
            check_login_rate(conn, "synthetic-ip", "reader")
        assert exc.value.status_code == 429


def test_employee_tool_access_defaults_closed_and_can_be_granted(temp_db):
    from app.routers.mcp import McpMappingRequest, upsert_mcp_mapping
    with temp_db.get_conn() as conn:
        now = now_iso()
        conn.execute("INSERT INTO users (id,username,password_hash,role,enabled,created_at,updated_at) VALUES ('employee','employee','','user',1,?,?)", (now, now))
        conn.execute("INSERT INTO mcp_servers (id,name,transport,endpoint_url,enabled,status,tools_json,created_at,updated_at) VALUES ('erp','ERP','http','http://unused',1,'healthy','[{\"name\":\"lookup\"}]',?,?)", (now, now))
    upsert_mcp_mapping(McpMappingRequest(server_id="erp", tool_name="lookup", capability="read", chat_enabled=True))
    with temp_db.get_conn() as conn:
        assert mcp_tools.list_chat_tools(conn, "employee") == []
        assert len(mcp_tools.list_chat_tools(conn, "user_admin")) == 1
    upsert_mcp_mapping(McpMappingRequest(server_id="erp", tool_name="lookup", capability="read", chat_enabled=True, allowed_roles=["admin", "user"]))
    with temp_db.get_conn() as conn:
        assert len(mcp_tools.list_chat_tools(conn, "employee")) == 1
