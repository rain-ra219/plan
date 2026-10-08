from __future__ import annotations

import pytest
import json

from app.database import get_conn, now_iso
from tools.knowledge_base.service import create_knowledge_base
from tools.rag_chat import service
from tools.knowledge_base import service as knowledge_service


USER_ID = "user_admin"


def add_text_model(conn, profile_id="model_text_test", name="测试回答模型"):
    current = now_iso()
    conn.execute(
        """
        INSERT INTO model_profiles (
            id, name, purpose, base_url, api_key, model, auth_mode, provider_mode,
            enabled, is_default, created_at, updated_at
        ) VALUES (?, ?, 'text', 'https://example.com/v1', 'test-key',
                  'test-model', 'bearer', 'chat', 1, 0, ?, ?)
        """,
        (profile_id, name, current, current),
    )


def test_chat_persists_messages_and_sources(temp_db, monkeypatch):
    monkeypatch.setattr(service, "route_question", lambda *a: {"route": "knowledge"})
    prompts = []
    monkeypatch.setattr(
        service,
        "search_knowledge",
        lambda *args, **kwargs: [
            {"filename": "售后制度.pdf", "page": 2, "text": "签收后7天内可以申请退货", "rerank_score": 0.98}
        ],
    )
    monkeypatch.setattr(
        service,
        "generate_text",
        lambda prompt, config, system: prompts.append(prompt) or "签收后7天内可以申请退货。[1]",
    )

    with get_conn() as conn:
        add_text_model(conn)
        knowledge_base = create_knowledge_base(conn, "售后知识库")
        first = service.ask_knowledge_base(conn, knowledge_base["id"], "多久可以退货？", user_id=USER_ID)
        second = service.ask_knowledge_base(
            conn,
            knowledge_base["id"],
            "需要什么条件？",
            user_id=USER_ID,
            session_id=first["session"]["id"],
        )
        messages = service.get_messages(conn, first["session"]["id"], USER_ID)

    assert first["assistant_message"]["sources"][0]["filename"] == "售后制度.pdf"
    assert second["session"]["id"] == first["session"]["id"]
    assert len(messages) == 4
    assert "多久可以退货" in prompts[1]
    assert "售后制度.pdf" in prompts[1]


def test_chat_without_sources_returns_grounded_message(temp_db, monkeypatch):
    monkeypatch.setattr(service, "search_knowledge", lambda *args, **kwargs: [])
    with get_conn() as conn:
        knowledge_base = create_knowledge_base(conn, "空知识库")
        result = service.ask_knowledge_base(conn, knowledge_base["id"], "产品价格是多少？", user_id=USER_ID)

    assert "没有找到足够相关" in result["assistant_message"]["content"]
    assert result["assistant_message"]["sources"] == []


def test_chat_uses_selected_model_profile(temp_db, monkeypatch):
    monkeypatch.setattr(service, "route_question", lambda *a: {"route": "knowledge"})
    captured = {}
    monkeypatch.setattr(
        service,
        "search_knowledge",
        lambda *args, **kwargs: [{"filename": "测试.txt", "page": 1, "text": "项目代号 Aurora-27"}],
    )
    monkeypatch.setattr(
        service,
        "generate_text",
        lambda prompt, config, system: captured.update(config) or "项目代号是 Aurora-27。[1]",
    )

    with get_conn() as conn:
        add_text_model(conn, "model_first", "模型一")
        add_text_model(conn, "model_selected", "模型二")
        knowledge_base = create_knowledge_base(conn, "模型选择测试")
        result = service.ask_knowledge_base(
            conn,
            knowledge_base["id"],
            "项目代号是什么？",
            user_id=USER_ID,
            model_profile_id="model_selected",
        )

    assert captured["profileId"] == "model_selected"
    assert captured["profileName"] == "模型二"
    assert result["assistant_message"]["model_profile_id"] == "model_selected"
    assert result["assistant_message"]["model_profile_name"] == "模型二"
    assert result["assistant_message"]["model_name"] == "test-model"


def test_chat_sessions_are_isolated_by_user(temp_db, monkeypatch):
    monkeypatch.setattr(service, "search_knowledge", lambda *args, **kwargs: [])
    with get_conn() as conn:
        current = now_iso()
        conn.execute(
            "INSERT INTO users (id, username, password_hash, role, enabled, avatar, created_at, updated_at) VALUES ('user_second', 'second-user', '', 'user', 1, '', ?, ?)",
            (current, current),
        )
        knowledge_base = create_knowledge_base(conn, "隔离测试知识库")
        result = service.ask_knowledge_base(
            conn,
            knowledge_base["id"],
            "这是一条私有问题",
            user_id=USER_ID,
        )

        assert len(service.list_sessions(conn, USER_ID)) == 1
        assert service.list_sessions(conn, "user_second") == []
        with pytest.raises(ValueError):
            service.get_messages(conn, result["session"]["id"], "user_second")


def test_multi_knowledge_search_embeds_once_and_reranks_globally(temp_db, monkeypatch):
    embedded = []
    reranked = []
    monkeypatch.setattr(
        knowledge_service,
        "embed_texts",
        lambda conn, texts: embedded.append(texts) or [[0.1, 0.2]],
    )
    monkeypatch.setattr(
        knowledge_service,
        "search_chunks",
        lambda base_url, collection, knowledge_base_id, vector, limit, **kwargs: [
            {"filename": f"{knowledge_base_id}.txt", "page": 1, "text": knowledge_base_id}
        ],
    )
    monkeypatch.setattr(
        knowledge_service,
        "rerank_documents",
        lambda conn, query, matches, top_n: reranked.extend(matches) or matches[:top_n],
    )

    with get_conn() as conn:
        first = create_knowledge_base(conn, "知识库一")
        second = create_knowledge_base(conn, "知识库二")
        for knowledge_base in (first, second):
            conn.execute(
                """
                INSERT INTO knowledge_documents (
                    id, knowledge_base_id, filename, content_type, size_bytes, storage_path,
                    file_hash, status, chunk_count, created_at, updated_at
                ) VALUES (?, ?, ?, 'text/plain', 1, ?, ?, 'ready', 1, ?, ?)
                """,
                (
                    f"doc_{knowledge_base['id']}", knowledge_base["id"], "测试.txt",
                    "unused", f"hash_{knowledge_base['id']}", now_iso(), now_iso(),
                ),
            )
        result = knowledge_service.search_knowledge_bases(
            conn,
            [first["id"], second["id"]],
            "统一检索",
        )

    assert embedded == [["统一检索"]]
    assert len(reranked) == 2
    assert {item["knowledge_base_name"] for item in result} == {"知识库一", "知识库二"}


def test_chat_combines_authorized_read_only_mcp_result_with_rag(temp_db, monkeypatch):
    from tools.rag_chat import mcp_tools

    prompts = []
    responses = iter(
        [
            '{"route":"hybrid","serverId":"mcp_erp","toolName":"get_order","arguments":{"customer":"张三"}}',
            "张三最近订单签收5天，仍在7天售后期限内。[1][2]",
        ]
    )
    monkeypatch.setattr(
        service,
        "search_knowledge",
        lambda *args, **kwargs: [
            {"filename": "售后制度.pdf", "page": 2, "text": "签收后7天内可以申请售后"}
        ],
    )
    monkeypatch.setattr(
        service,
        "generate_text",
        lambda prompt, config, system: prompts.append(prompt) or next(responses),
    )
    monkeypatch.setattr(
        mcp_tools,
        "call_tool",
        lambda *args, **kwargs: {
            "resultType": "complete",
            "structuredContent": {"orderNo": "ORD-1001", "signedDays": 5, "status": "已签收"},
        },
    )

    with get_conn() as conn:
        add_text_model(conn)
        knowledge_base = create_knowledge_base(conn, "售后知识库")
        current = now_iso()
        conn.execute(
            """
            INSERT INTO mcp_servers (
                id, name, transport, endpoint_url, enabled, status, tools_json,
                protocol_version, protocol_mode, created_at, updated_at
            ) VALUES ('mcp_erp', 'ERP', 'http', 'https://erp.example.com/mcp', 1, 'healthy', ?,
                      '2026-07-28', 'modern', ?, ?)
            """,
            (
                json.dumps(
                    [
                        {
                            "name": "get_order",
                            "description": "按照客户名称查询最近订单",
                            "inputSchema": {
                                "type": "object",
                                "properties": {"customer": {"type": "string"}},
                                "required": ["customer"],
                            },
                        }
                    ],
                    ensure_ascii=False,
                ),
                current,
                current,
            ),
        )
        conn.execute(
            """
            INSERT INTO mcp_tool_mappings (
                server_id, tool_name, capability, enabled, chat_enabled, read_only, created_at, updated_at
            ) VALUES ('mcp_erp', 'get_order', 'erp.order.read', 1, 1, 1, ?, ?)
            """,
            (current, current),
        )

        result = service.ask_knowledge_base(
            conn,
            knowledge_base["id"],
            "查询客户张三最近一笔订单，判断是否需要售后",
            user_id=USER_ID,
        )
        logs = conn.execute("SELECT * FROM mcp_call_logs").fetchall()

    assert result["assistant_message"]["content"].startswith("张三最近订单")
    assert {source.get("source_type", "rag") for source in result["assistant_message"]["sources"]} == {"rag", "mcp"}
    assert "ORD-1001" in prompts[1]
    assert "售后制度.pdf" in prompts[1]
    assert len(logs) == 1
    assert logs[0]["status"] == "success"


def test_chat_does_not_expose_unapproved_mcp_mapping(temp_db, monkeypatch):
    from tools.rag_chat import mcp_tools

    called = []
    monkeypatch.setattr(service, "search_knowledge", lambda *args, **kwargs: [])
    monkeypatch.setattr(mcp_tools, "call_tool", lambda *args, **kwargs: called.append(True) or {})

    with get_conn() as conn:
        knowledge_base = create_knowledge_base(conn, "空知识库")
        current = now_iso()
        conn.execute(
            """
            INSERT INTO mcp_servers (
                id, name, transport, endpoint_url, enabled, status, tools_json, created_at, updated_at
            ) VALUES ('mcp_private', 'ERP', 'http', 'https://erp.example.com/mcp', 1, 'healthy',
                      '[{"name":"update_order","inputSchema":{"type":"object"}}]', ?, ?)
            """,
            (current, current),
        )
        conn.execute(
            """
            INSERT INTO mcp_tool_mappings (
                server_id, tool_name, capability, enabled, chat_enabled, read_only, created_at, updated_at
            ) VALUES ('mcp_private', 'update_order', 'erp.order.update', 1, 1, 0, ?, ?)
            """,
            (current, current),
        )
        result = service.ask_knowledge_base(
            conn,
            knowledge_base["id"],
            "修改订单",
            user_id=USER_ID,
        )

    assert called == []
    assert "没有找到足够相关" in result["assistant_message"]["content"]
