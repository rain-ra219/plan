from __future__ import annotations

import os
import uuid

import pytest

from tools.knowledge_base.vector_store import (
    delete_collection,
    ensure_collection,
    search_chunks,
    upsert_chunks,
)


pytestmark = pytest.mark.skipif(os.getenv("RUN_QDRANT_TEST") != "1", reason="Qdrant integration test is opt-in")


def test_qdrant_upsert_search_and_delete():
    base_url = os.getenv("QDRANT_TEST_URL", "http://127.0.0.1:6333")
    collection = f"test_{uuid.uuid4().hex}"
    document = {"id": "doc_test", "filename": "policy.pdf"}
    chunks = [
        {"index": 0, "page": 1, "text": "退货期限为7天"},
        {"index": 1, "page": 2, "text": "不锈钢接头耐腐蚀"},
    ]
    vectors = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    try:
        ensure_collection(base_url, collection, 3)
        upsert_chunks(base_url, collection, "kb_test", document, chunks, vectors)
        results = search_chunks(base_url, collection, "kb_test", [0.99, 0.01, 0.0], limit=2)

        assert results[0]["text"] == "退货期限为7天"
        assert results[0]["filename"] == "policy.pdf"
    finally:
        delete_collection(base_url, collection)

