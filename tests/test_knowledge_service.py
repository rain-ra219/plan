from __future__ import annotations

from io import BytesIO

from docx import Document

from app.database import get_conn
from tools.knowledge_base import service


def docx_bytes(text: str) -> bytes:
    buffer = BytesIO()
    document = Document()
    document.add_paragraph(text)
    document.save(buffer)
    return buffer.getvalue()


def test_document_upload_queues_and_ingests(temp_db, monkeypatch):
    captured = {}
    monkeypatch.setattr(service, "embed_texts", lambda conn, texts: [[1.0, 0.0, 0.5] for _ in texts])
    monkeypatch.setattr(service, "ensure_collection", lambda base_url, collection, vector_size: captured.update({"size": vector_size}))
    monkeypatch.setattr(service, "delete_document_points", lambda *args: None)
    monkeypatch.setattr(
        service,
        "upsert_chunks",
        lambda base_url, collection, knowledge_base_id, document, chunks, vectors: captured.update({"chunks": chunks, "vectors": vectors}),
    )

    with get_conn() as conn:
        knowledge_base = service.create_knowledge_base(conn, "产品资料")
        uploaded = service.save_document(
            conn,
            knowledge_base["id"],
            "说明书.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            docx_bytes("304不锈钢接头具有耐腐蚀和高强度特点。"),
        )
        queue = conn.execute("SELECT * FROM task_queue WHERE id = ?", (uploaded["queue_task_id"],)).fetchone()

        assert uploaded["status"] == "queued"
        assert queue["workflow_id"] == "knowledge-document-ingest"

        result = service.run_ingestion_workflow(conn, uploaded["id"])
        document = conn.execute("SELECT * FROM knowledge_documents WHERE id = ?", (uploaded["id"],)).fetchone()

    assert result["status"] == "ready"
    assert document["status"] == "ready"
    assert document["chunk_count"] == 1
    assert captured["size"] == 3
    assert "304不锈钢接头" in captured["chunks"][0]["text"]


def test_search_uses_embedding_qdrant_and_rerank(temp_db, monkeypatch):
    monkeypatch.setattr(service, "embed_texts", lambda conn, texts: [[0.2, 0.8]])
    monkeypatch.setattr(
        service,
        "search_chunks",
        lambda *args, **kwargs: [
            {"filename": "A.pdf", "page": 1, "text": "普通资料", "vector_score": 0.9},
            {"filename": "B.pdf", "page": 2, "text": "退货期限为7天", "vector_score": 0.8},
        ],
    )
    monkeypatch.setattr(
        service,
        "rerank_documents",
        lambda conn, query, documents, top_n: [{**documents[1], "rerank_score": 0.99}],
    )

    with get_conn() as conn:
        knowledge_base = service.create_knowledge_base(conn, "公司制度")
        document = service.save_document(conn, knowledge_base["id"], "制度.docx", "application/docx", docx_bytes("退货制度"))
        conn.execute("UPDATE knowledge_documents SET status = 'ready' WHERE id = ?", (document["id"],))
        result = service.search_knowledge(conn, knowledge_base["id"], "多久可以退货")

    assert result[0]["filename"] == "B.pdf"
    assert result[0]["rerank_score"] == 0.99


def test_duplicate_document_is_not_queued_twice(temp_db):
    content = docx_bytes("重复文档")
    with get_conn() as conn:
        knowledge_base = service.create_knowledge_base(conn, "测试库")
        first = service.save_document(conn, knowledge_base["id"], "a.docx", "application/docx", content)
        second = service.save_document(conn, knowledge_base["id"], "b.docx", "application/docx", content)
        count = conn.execute("SELECT COUNT(*) AS count FROM task_queue WHERE source = 'knowledge'").fetchone()["count"]

    assert first["created"] is True
    assert second["created"] is False
    assert count == 1
