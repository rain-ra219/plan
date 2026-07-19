from __future__ import annotations

from app.database import get_conn, now_iso
from tools.knowledge_base.service import create_knowledge_base
from tools.rag_chat import service


def add_text_model(conn):
    current = now_iso()
    conn.execute(
        """
        INSERT INTO model_profiles (
            id, name, purpose, base_url, api_key, model, auth_mode, provider_mode,
            enabled, is_default, created_at, updated_at
        ) VALUES ('model_text_test', '测试回答模型', 'text', 'https://example.com/v1', 'test-key',
                  'test-model', 'bearer', 'chat', 1, 0, ?, ?)
        """,
        (current, current),
    )


def test_chat_persists_messages_and_sources(temp_db, monkeypatch):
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
        first = service.ask_knowledge_base(conn, knowledge_base["id"], "多久可以退货？")
        second = service.ask_knowledge_base(
            conn,
            knowledge_base["id"],
            "需要什么条件？",
            session_id=first["session"]["id"],
        )
        messages = service.get_messages(conn, first["session"]["id"])

    assert first["assistant_message"]["sources"][0]["filename"] == "售后制度.pdf"
    assert second["session"]["id"] == first["session"]["id"]
    assert len(messages) == 4
    assert "多久可以退货" in prompts[1]
    assert "售后制度.pdf" in prompts[1]


def test_chat_without_sources_returns_grounded_message(temp_db, monkeypatch):
    monkeypatch.setattr(service, "search_knowledge", lambda *args, **kwargs: [])
    with get_conn() as conn:
        knowledge_base = create_knowledge_base(conn, "空知识库")
        result = service.ask_knowledge_base(conn, knowledge_base["id"], "产品价格是多少？")

    assert "没有找到足够相关" in result["assistant_message"]["content"]
    assert result["assistant_message"]["sources"] == []

