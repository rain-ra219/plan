from __future__ import annotations

import json

import pytest

from app.database import now_iso
from tools.knowledge_base.service import create_knowledge_base
from tools.rag_chat import mcp_tools, service


@pytest.fixture
def routing_env(temp_db, monkeypatch):
    monkeypatch.setattr(service, "get_model_profile_config", lambda *a: {"apiKey": "test", "model": "fixture"})
    now = now_iso()
    with temp_db.get_conn() as conn:
        kb = create_knowledge_base(conn, "routing fixture")
        conn.execute("""INSERT INTO mcp_servers (id,name,transport,endpoint_url,enabled,status,tools_json,
            protocol_version,protocol_mode,created_at,updated_at) VALUES ('erp','ERP','http','http://unused',1,'healthy',?,
            '2026-07-28','modern',?,?)""", (json.dumps([{
                "name": "invoice", "description": "invoice lookup", "inputSchema": {"type": "object",
                    "properties": {"id": {"type": "string"}}, "required": ["id"], "additionalProperties": False},
            }]), now, now))
        conn.execute("""INSERT INTO mcp_tool_mappings (server_id,tool_name,capability,enabled,chat_enabled,read_only,created_at,updated_at)
            VALUES ('erp','invoice','invoice.read',1,1,1,?,?)""", (now, now))
    return temp_db, kb["id"]


def decision(route, arguments=None):
    uses_tool = route in {"tool", "hybrid"}
    return {"route": route, "toolName": "invoice" if uses_tool else "", "serverId": "erp" if uses_tool else "",
            "arguments": (arguments if arguments is not None else {"id": "536365"}) if uses_tool else {}}


@pytest.mark.parametrize("route,expected_steps", [
    ("tool", ["route", "tool", "answer"]),
    ("knowledge", ["route", "retrieval", "answer"]),
    ("hybrid", ["route", "tool", "retrieval", "answer"]),
    ("direct", ["route"]),
    ("clarify", ["route"]),
])
def test_route_precedes_only_required_data_sources(routing_env, monkeypatch, route, expected_steps):
    db, kb = routing_env
    steps = []

    def generate(prompt, **kwargs):
        if kwargs['system'] == mcp_tools.ROUTER_SYSTEM:
            steps.append("route")
            return json.dumps(decision(route))
        steps.append("answer")
        return "已核实。[1]"

    monkeypatch.setattr(service, "generate_text", generate)
    monkeypatch.setattr(service, "search_knowledge", lambda *a, **kw: steps.append("retrieval") or [{"filename": "policy.txt", "text": "规则", "page": 1}])
    monkeypatch.setattr(mcp_tools, "call_tool", lambda *a, **kw: steps.append("tool") or {"structuredContent": {"total": "139.12"}})
    with db.get_conn() as conn:
        result = service.ask_knowledge_base(conn, kb, "问题", user_id="user_admin")
    assert steps == expected_steps
    trace = result["assistant_message"]["trace"]
    assert trace["routing"]["route"] == route
    assert ("retrieval" in trace["stages_ms"]) == (route in {"knowledge", "hybrid"})


def test_tool_query_works_when_knowledge_search_is_broken(routing_env, monkeypatch):
    db, kb = routing_env
    def unavailable(*a, **kw):
        pytest.fail("tool-only queries must not touch the embedding/index path")
    monkeypatch.setattr(service, "search_knowledge", unavailable)
    monkeypatch.setattr(service, "generate_text", lambda *a, **kw: json.dumps(decision("tool")) if kw['system'] == mcp_tools.ROUTER_SYSTEM else "139.12 GBP。[1]")
    monkeypatch.setattr(mcp_tools, "call_tool", lambda *a, **kw: {"structuredContent": {"total": "139.12"}})
    with db.get_conn() as conn:
        # A real incompatible index identity exists; skipping retrieval is intentional.
        conn.execute("UPDATE knowledge_bases SET embedding_signature='old-model' WHERE id=?", (kb,))
        result = service.ask_knowledge_base(conn, kb, "查询发票536365", user_id="user_admin")
    assert result["assistant_message"]["content"] == "139.12 GBP。[1]"
    assert result["assistant_message"]["trace"]["retrieval_status"] == "skipped"


@pytest.mark.parametrize("bad_decision", [
    "not-json", '{"route":"knowledge"}',
    json.dumps({**decision("tool"), "serverId": "unapproved"}),
    json.dumps({**decision("tool"), "route": "direct"}),
])
def test_invalid_or_unauthorized_routing_never_executes_or_answers(routing_env, monkeypatch, bad_decision):
    db, kb = routing_env
    monkeypatch.setattr(service, "generate_text", lambda *a, **kw: bad_decision)
    monkeypatch.setattr(service, "search_knowledge", lambda *a, **kw: pytest.fail("invalid routing must stop"))
    monkeypatch.setattr(mcp_tools, "call_tool", lambda *a, **kw: pytest.fail("unauthorized tool must not run"))
    with db.get_conn() as conn:
        result = service.ask_knowledge_base(conn, kb, "查询", user_id="user_admin")
    assert "未能可靠判断查询路径" in result["assistant_message"]["content"]
    assert result["assistant_message"]["sources"] == []


def test_hybrid_missing_arguments_resumes_original_question_without_rerouting(routing_env, monkeypatch):
    db, kb = routing_env
    routes, queries, prompts, calls = [], [], [], []
    question = "查发票并根据制度解释取消标记"
    def generate(prompt, **kwargs):
        if kwargs['system'] == mcp_tools.ROUTER_SYSTEM:
            routes.append(prompt)
            return json.dumps(decision("hybrid", {}))
        prompts.append(prompt)
        return "记录已查到，取消不等于退款。[1][2]"
    monkeypatch.setattr(service, "generate_text", generate)
    monkeypatch.setattr(service, "search_knowledge", lambda conn, kb, query, **kw: queries.append(query) or [{"filename": "policy.txt", "page": 1, "text": "取消不等于退款"}])
    monkeypatch.setattr(mcp_tools, "call_tool", lambda *a, **kw: calls.append(a[2]) or {"structuredContent": {"found": True}})
    with db.get_conn() as conn:
        first = service.ask_knowledge_base(conn, kb, question, user_id="user_admin")
        assert queries == calls == []
        assert first["assistant_message"]["sources"][0]["status"] == "input_required"
        second = service.ask_knowledge_base(conn, kb, "已补充查询参数", user_id="user_admin", session_id=first["session"]["id"], tool_inputs={"id": "536365"})
        assert conn.execute("SELECT pending_tool_json FROM chat_sessions WHERE id=?", (first["session"]["id"],)).fetchone()[0] == "{}"
    assert len(routes) == 1 and calls == [{"id": "536365"}]
    assert question in queries[0] and question in prompts[0]
    assert second["assistant_message"]["trace"]["routing"] == {"route": "hybrid", "resumed": True, "tool_name": "invoice", "server_id": "erp"}


def test_cancel_pending_does_not_route_retrieve_or_call(routing_env, monkeypatch):
    db, kb = routing_env
    monkeypatch.setattr(service, "generate_text", lambda *a, **kw: json.dumps(decision("tool", {})))
    with db.get_conn() as conn:
        first = service.ask_knowledge_base(conn, kb, "查发票", user_id="user_admin")
        monkeypatch.setattr(service, "generate_text", lambda *a, **kw: pytest.fail("cancel must not invoke a model"))
        monkeypatch.setattr(service, "search_knowledge", lambda *a, **kw: pytest.fail("cancel must not retrieve"))
        monkeypatch.setattr(mcp_tools, "call_tool", lambda *a, **kw: pytest.fail("cancel must not call a tool"))
        result = service.ask_knowledge_base(conn, kb, "取消", user_id="user_admin", session_id=first["session"]["id"], cancel_tool=True)
        assert conn.execute("SELECT pending_tool_json FROM chat_sessions WHERE id=?", (first["session"]["id"],)).fetchone()[0] == "{}"
    assert result["assistant_message"]["content"] == "已取消本次工具查询。"


def test_retrieval_failure_preserves_tool_data_without_policy_conclusion(routing_env, monkeypatch):
    db, kb = routing_env
    prompts = []
    def broken_search(*a, **kw):
        raise ValueError("incompatible embedding")
    def generate(prompt, **kwargs):
        if kwargs['system'] == mcp_tools.ROUTER_SYSTEM:
            return json.dumps(decision("hybrid"))
        prompts.append(prompt)
        return "工具金额139.12 GBP，缺少制度无法判断。[1]"
    monkeypatch.setattr(service, "search_knowledge", broken_search)
    monkeypatch.setattr(service, "generate_text", generate)
    monkeypatch.setattr(mcp_tools, "call_tool", lambda *a, **kw: {"structuredContent": {"total": "139.12"}})
    with db.get_conn() as conn:
        result = service.ask_knowledge_base(conn, kb, "查交易并按制度判断", user_id="user_admin")
    assert "知识库依据未取得" in prompts[0]
    assert result["assistant_message"]["content"].startswith("未取得所需的知识库依据")
    assert result["assistant_message"]["trace"]["retrieval_status"] == "failed"
    assert result["assistant_message"]["sources"][0]["source_type"] == "mcp"


def test_tool_permission_revoked_during_routing_prevents_call(routing_env, monkeypatch):
    db, kb = routing_env
    def revoke(*a, **kw):
        with db.get_conn() as conn:
            conn.execute("UPDATE mcp_tool_mappings SET enabled=0 WHERE server_id='erp'")
        return json.dumps(decision("tool"))
    monkeypatch.setattr(service, "generate_text", revoke)
    monkeypatch.setattr(mcp_tools, "call_tool", lambda *a, **kw: pytest.fail("revoked tool must not execute"))
    with db.get_conn() as conn:
        with pytest.raises(PermissionError):
            service.ask_knowledge_base(conn, kb, "查询发票", user_id="user_admin")


def test_invalid_parameters_are_rejected_before_transport(routing_env, monkeypatch):
    db, kb = routing_env
    monkeypatch.setattr(service, "generate_text", lambda *a, **kw: json.dumps(decision("tool", {"id": 536365})))
    monkeypatch.setattr(mcp_tools, "call_tool", lambda *a, **kw: pytest.fail("invalid argument must not reach MCP"))
    with db.get_conn() as conn:
        result = service.ask_knowledge_base(conn, kb, "查询发票", user_id="user_admin")
    assert result["assistant_message"]["sources"][0]["status"] == "failed"
    assert "业务工具查询失败" in result["assistant_message"]["content"]


def test_department_center_preserves_both_mcp_switches(routing_env):
    from app.routers.agents import overview
    db, _ = routing_env
    def enabled():
        return next(r["enabled"] for r in overview()["mcp"] if r["server"] == "erp" and r["name"] == "invoice")
    assert enabled()
    with db.get_conn() as conn:
        conn.execute("UPDATE mcp_tool_mappings SET enabled=0 WHERE server_id='erp'")
    assert not enabled()
    with db.get_conn() as conn:
        conn.execute("UPDATE mcp_tool_mappings SET enabled=1 WHERE server_id='erp'")
        conn.execute("UPDATE mcp_servers SET enabled=0 WHERE id='erp'")
    assert not enabled()


def test_context_window_applies_to_router_answers_and_session_boundaries(routing_env, monkeypatch):
    from app import catalog, chat_context
    from tools.rag_chat.prompts import bounded_history

    db, kb = routing_env
    captures = []

    def generate(prompt, **kwargs):
        captures.append(prompt)
        if kwargs["system"] == mcp_tools.ROUTER_SYSTEM:
            return json.dumps(decision("knowledge"))
        return "本次答复。[1]"

    monkeypatch.setattr(service, "generate_text", generate)
    monkeypatch.setattr(service, "search_knowledge", lambda *a, **kw: [{"filename": "test", "text": "样本"}])
    with db.get_conn() as conn:
        def ask(n, sid=""):
            captures.clear()
            reply = service.ask_knowledge_base(conn, kb, f"核对记录编号 X{n}Z", user_id="user_admin", session_id=sid)
            assert len(captures) == 2
            return reply["session"]["id"]

        sid = ask(1)
        for n in range(2, 8):
            ask(n, sid)
        for prompt in captures:
            assert "X1Z" not in prompt
            assert all(f"X{i}Z" in prompt for i in range(2, 8))
        assert not chat_context.recent_turns(conn, sid, "another_user")
        assert ask(8) != sid
        assert all("X7Z" not in p and "X2Z" not in p for p in captures)
        catalog.save(conn, chat_context.SETTING, 2)
        conn.commit()
        ask(9, sid)
        for prompt in captures:
            assert "X6Z" in prompt and "X7Z" in prompt
            assert "X5Z" not in prompt and "X8Z" not in prompt
        assert len(service.get_messages(conn, sid, "user_admin")) == 16

    clipped = bounded_history([{"role": role, "content": "长" * 2000}
                               for _ in range(5) for role in ("user", "assistant")])
    assert len(clipped) == 10 and all(m["content"] for m in clipped)
    assert sum(len(m["content"].encode()) for m in clipped) <= 4000
