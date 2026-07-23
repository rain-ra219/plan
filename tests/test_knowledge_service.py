from __future__ import annotations

from io import BytesIO

from docx import Document
import pytest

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
            "structure_aware",
            600,
            80,
        )
        queue = conn.execute("SELECT * FROM task_queue WHERE id = ?", (uploaded["queue_task_id"],)).fetchone()

        assert uploaded["status"] == "queued"
        assert queue["workflow_id"] == "knowledge-document-ingest"

        result = service.run_ingestion_workflow(conn, uploaded["id"])
        document = conn.execute("SELECT * FROM knowledge_documents WHERE id = ?", (uploaded["id"],)).fetchone()
        stored_chunks = conn.execute(
            "SELECT * FROM knowledge_chunks WHERE document_id = ? ORDER BY chunk_index",
            (uploaded["id"],),
        ).fetchall()

    assert result["status"] == "ready"
    assert document["status"] == "ready"
    assert document["chunk_count"] == 1
    assert document["chunk_strategy"] == "structure_aware"
    assert document["chunk_size"] == 600
    assert document["chunk_overlap"] == 80
    assert len(stored_chunks) == 1
    assert "304不锈钢接头" in stored_chunks[0]["content"]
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


def test_ready_document_chunks_are_loaded_from_vector_store(temp_db, monkeypatch):
    captured = {}
    monkeypatch.setattr(
        service,
        "load_document_chunks",
        lambda base_url, collection, document_id: captured.update(
            {"base_url": base_url, "collection": collection, "document_id": document_id}
        ) or [{"chunk_index": 0, "page": 1, "text": "测试片段", "character_count": 4}],
    )

    with get_conn() as conn:
        knowledge_base = service.create_knowledge_base(conn, "片段预览测试")
        document = service.save_document(
            conn,
            knowledge_base["id"],
            "preview.txt",
            "text/plain",
            "测试片段".encode("utf-8"),
        )
        conn.execute(
            "UPDATE knowledge_documents SET status = 'ready' WHERE id = ?",
            (document["id"],),
        )
        chunks = service.get_document_chunks(conn, document["id"])
        stored = conn.execute(
            "SELECT content FROM knowledge_chunks WHERE document_id = ?",
            (document["id"],),
        ).fetchall()

    assert chunks[0]["text"] == "测试片段"
    assert captured["collection"] == knowledge_base["vector_collection"]
    assert captured["document_id"] == document["id"]
    assert stored[0]["content"] == "测试片段"


def test_reindex_updates_settings_and_uses_versioned_queue_key(temp_db):
    with get_conn() as conn:
        knowledge_base = service.create_knowledge_base(conn, "重新索引测试")
        document = service.save_document(conn, knowledge_base["id"], "guide.txt", "text/plain", b"guide")
        conn.execute("UPDATE knowledge_documents SET status = 'ready', chunk_count = 1 WHERE id = ?", (document["id"],))

        reindexed = service.reindex_document(conn, document["id"], "structure_aware", 500, 50)
        queue = conn.execute("SELECT source_key FROM task_queue WHERE id = ?", (reindexed["queue_task_id"],)).fetchone()

        assert reindexed["status"] == "queued"
        assert reindexed["index_version"] == 2
        assert reindexed["chunk_strategy"] == "structure_aware"
        assert reindexed["chunk_size"] == 500
        assert reindexed["chunk_overlap"] == 50
        assert queue["source_key"] == f"knowledge:{document['id']}:v2"

        with pytest.raises(ValueError, match="正在处理"):
            service.reindex_document(conn, document["id"], "fixed_size", 800, 120)
