from __future__ import annotations

from io import BytesIO

from docx import Document
from fastapi.testclient import TestClient

from app.main import app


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
    )
    assert uploaded.status_code == 200
    assert uploaded.json()["status"] == "queued"

    documents = client.get(f"/api/knowledge-bases/{knowledge_base_id}/documents")
    assert documents.status_code == 200
    assert documents.json()[0]["filename"] == "test.docx"

    text_uploaded = client.post(
        f"/api/knowledge-bases/{knowledge_base_id}/documents",
        files={"file": ("notes.txt", "文本知识测试".encode("utf-8"), "text/plain")},
    )
    assert text_uploaded.status_code == 200
    assert text_uploaded.json()["filename"] == "notes.txt"

