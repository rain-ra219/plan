from __future__ import annotations

from io import BytesIO

from docx import Document
from fastapi.testclient import TestClient

from app.database import get_conn
from app.main import app
from app.routers import knowledge as knowledge_router


def document_bytes() -> bytes:
    buffer = BytesIO()
    document = Document()
    document.add_paragraph("知识库接口测试文档")
    document.save(buffer)
    return buffer.getvalue()


def test_knowledge_base_and_upload_api(temp_db, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    client = TestClient(app)

    created = client.post("/api/knowledge-bases", json={"name": "接口测试库", "description": "测试"})
    assert created.status_code == 200
    knowledge_base_id = created.json()["id"]

    uploaded = client.post(
        f"/api/knowledge-bases/{knowledge_base_id}/documents",
        files={"file": ("test.docx", document_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"level":2,"chunk_strategy": "structure_aware", "chunk_size": "600", "chunk_overlap": "80"},
    )
    assert uploaded.status_code == 200
    assert uploaded.json()["status"] == "review"
    assert uploaded.json()["chunk_strategy"] == "structure_aware"
    assert uploaded.json()["chunk_size"] == 600
    assert uploaded.json()["chunk_overlap"] == 80

    pending_chunks = client.get(f"/api/knowledge-documents/{uploaded.json()['id']}/chunks")
    assert pending_chunks.status_code == 409

    monkeypatch.setattr(
        knowledge_router,
        "get_document_chunks",
        lambda conn, document_id: [
            {"chunk_index": 0, "page": 1, "text": "知识库接口测试文档", "character_count": 9}
        ],
    )
    chunks = client.get(f"/api/knowledge-documents/{uploaded.json()['id']}/chunks")
    assert chunks.status_code == 200
    assert chunks.json()[0]["text"] == "知识库接口测试文档"

    documents = client.get(f"/api/knowledge-bases/{knowledge_base_id}/documents")
    assert documents.status_code == 200
    assert documents.json()[0]["filename"] == "test.docx"

    text_uploaded = client.post(
        f"/api/knowledge-bases/{knowledge_base_id}/documents",
        data={"level":1},
        files={"file": ("notes.txt", "文本知识测试".encode("utf-8"), "text/plain")},
    )
    assert text_uploaded.status_code == 200
    assert text_uploaded.json()["filename"] == "notes.txt"

    with get_conn() as conn:
        conn.execute(
            "UPDATE knowledge_documents SET status = 'ready', chunk_count = 1 WHERE id = ?",
            (uploaded.json()["id"],),
        )
    reindexed = client.post(
        f"/api/knowledge-documents/{uploaded.json()['id']}/reindex",
        json={"chunk_strategy": "fixed_size", "chunk_size": 400, "chunk_overlap": 40},
    )
    assert reindexed.status_code == 200
    assert reindexed.json()["status"] == "review"
    assert reindexed.json()["index_version"] == 2
