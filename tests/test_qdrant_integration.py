from __future__ import annotations

import os
import uuid

import httpx
import pytest

from app.database import now_iso
from tools.knowledge_base import service as knowledge, vector_store
from tools.knowledge_base.vector_store import (
    delete_collection,
    delete_document_points,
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
        new_document = {**document, "index_version": 2}
        upsert_chunks(base_url, collection, "kb_test", new_document, [{"index": 0, "page": 1, "text": "新版本"}], [[1.0, 0.0, 0.0]])
        old = search_chunks(base_url, collection, "kb_test", vectors[0], active_versions={"doc_test": 0})
        new = search_chunks(base_url, collection, "kb_test", vectors[0], active_versions={"doc_test": 2})
        assert old[0]["text"] == "退货期限为7天"
        assert new[0]["text"] == "新版本"
        delete_document_points(base_url, collection, "doc_test", version=0)
        assert search_chunks(base_url, collection, "kb_test", vectors[0], active_versions={"doc_test": 2})
    finally:
        delete_collection(base_url, collection)


@pytest.fixture
def live_collection():
    base_url = os.getenv("QDRANT_TEST_URL", "http://127.0.0.1:6333")
    collection = f"test_{uuid.uuid4().hex}"
    try:
        ensure_collection(base_url, collection, 3)
        yield base_url, collection
    finally:
        delete_collection(base_url, collection)


@pytest.fixture
def live_knowledge(temp_db, monkeypatch, live_collection):
    base_url, collection = live_collection
    # Only model providers are replaced. Parsing, SQLite, ingestion and Qdrant
    # use their real implementations, with synthetic data and no paid calls.
    monkeypatch.setenv("QDRANT_BASE_URL", base_url)
    monkeypatch.delenv("RAG_MIN_RERANK_SCORE", raising=False)
    monkeypatch.setattr(knowledge, "embed_texts", lambda conn, texts: [[1., 0., 0.] for _ in texts])
    monkeypatch.setattr(knowledge, "rerank_documents", lambda conn, query, rows, top_n: rows[:top_n])
    with temp_db.get_conn() as conn:
        now = now_iso()
        conn.execute("""INSERT INTO model_profiles
            (id,name,purpose,base_url,model,created_at,updated_at)
            VALUES ('synthetic-embedding','test','embedding','http://unused.invalid','test-3d',?,?)""", (now, now))
        kb = knowledge.create_knowledge_base(conn, "Synthetic integration knowledge")
        conn.execute("UPDATE knowledge_bases SET vector_collection=? WHERE id=?", (collection, kb["id"]))
    return kb["id"], base_url, collection


def test_legacy_missing_version_payload_and_kb_isolation(live_collection):
    base_url, collection = live_collection
    def point(kb, document, text, **extra):
        return {"id": str(uuid.uuid4()), "vector": [1., 0., 0.], "payload": {
            "knowledge_base_id": kb, "document_id": document, "text": text, **extra}}

    vector_store.request_json(base_url, "PUT", f"/collections/{collection}/points?wait=true", {"points": [
        point("kb_a", "doc", "legacy"),
        point("kb_a", "doc", "explicit zero", index_version=0),
        point("kb_a", "doc", "staged", index_version=7),
        point("kb_b", "doc", "different knowledge base"),
    ]})
    rows = search_chunks(base_url, collection, "kb_a", [1., 0., 0.], active_versions={"doc": 0})
    assert {row["text"] for row in rows} == {"legacy", "explicit zero"}
    rows = search_chunks(base_url, collection, "kb_a", [1., 0., 0.], active_versions={"doc": 7})
    assert [row["text"] for row in rows] == ["staged"]


def test_dimension_mismatch_preserves_existing_collection(live_collection):
    base_url, collection = live_collection
    upsert_chunks(base_url, collection, "kb", {"id": "doc", "filename": "a.txt"},
                  [{"index": 0, "page": 1, "text": "existing"}], [[1., 0., 0.]])
    with pytest.raises(vector_store.VectorStoreError, match="维度"):
        ensure_collection(base_url, collection, 4)
    assert search_chunks(base_url, collection, "kb", [1., 0., 0.])[0]["text"] == "existing"


def test_snapshot_download_restore_after_collection_loss(live_collection, tmp_path):
    base_url, collection = live_collection
    restored = f"test_{uuid.uuid4().hex}"
    upsert_chunks(base_url, collection, "kb", {"id": "doc", "filename": "policy.txt", "index_version": 7},
                  [{"index": 0, "page": 2, "text": "synthetic recoverable evidence"}], [[1., 0., 0.]])
    try:
        with httpx.Client(base_url=base_url, timeout=30, trust_env=False) as client:
            response = client.post(f"/collections/{collection}/snapshots?wait=true")
            response.raise_for_status()
            name = response.json()["result"]["name"]
            response = client.get(f"/collections/{collection}/snapshots/{name}")
            response.raise_for_status()
            snapshot = tmp_path / "collection.snapshot"
            snapshot.write_bytes(response.content)
            delete_collection(base_url, collection)
            with snapshot.open("rb") as archive:
                response = client.post(f"/collections/{restored}/snapshots/upload?priority=snapshot&wait=true",
                                       files={"snapshot": (snapshot.name, archive, "application/octet-stream")})
            response.raise_for_status()
        rows = search_chunks(base_url, restored, "kb", [1., 0., 0.], active_versions={"doc": 7})
        assert len(rows) == 1
        assert rows[0]["text"] == "synthetic recoverable evidence"
        assert rows[0]["page"] == 2 and rows[0]["filename"] == "policy.txt"
        assert rows[0]["vector_score"] == pytest.approx(1.)
    finally:
        delete_collection(base_url, restored)


def test_real_partial_batch_failure_then_recovery(temp_db, monkeypatch, live_knowledge):
    kb_id, base_url, collection = live_knowledge
    with temp_db.get_conn() as conn:
        document = knowledge.save_document(conn, kb_id, "large.txt", "text/plain", b"synthetic evidence " * 1000,
                                           chunk_size=200, chunk_overlap=0)
        initial = knowledge.run_ingestion_workflow(conn, document["id"])
        assert initial["chunks"] > 64
        old_version = knowledge.active_document_versions(conn, kb_id)[document["id"]]
        knowledge.reindex_document(conn, document["id"], "fixed_size", 200, 0)
        assert knowledge.search_knowledge(conn, kb_id, "evidence")[0]["index_version"] == old_version
        request = vector_store.request_json
        batches = []

        def fail_second_batch(base, method, path, payload=None, **kwargs):
            if method == "PUT" and path.endswith("/points?wait=true"):
                batches.append(payload["points"])
                if len(batches) == 2:
                    raise vector_store.VectorStoreError("synthetic second-batch outage")
            return request(base, method, path, payload, **kwargs)

        with monkeypatch.context() as fault:
            fault.setattr(vector_store, "request_json", fail_second_batch)
            with pytest.raises(vector_store.VectorStoreError, match="second-batch"):
                knowledge.run_ingestion_workflow(conn, document["id"])
        failed_version = batches[0][0]["payload"]["index_version"]
        assert len(vector_store.list_document_chunks(base_url, collection, document["id"], version=failed_version)) == 64
        assert knowledge.active_document_versions(conn, kb_id)[document["id"]] == old_version
        assert knowledge.search_knowledge(conn, kb_id, "evidence")[0]["index_version"] == old_version
        assert conn.execute("SELECT COUNT(*) FROM knowledge_chunks WHERE document_id=?", (document["id"],)).fetchone()[0] == initial["chunks"]
        recovered = knowledge.run_ingestion_workflow(conn, document["id"])
        active_version = knowledge.active_document_versions(conn, kb_id)[document["id"]]
        assert recovered["status"] == "ready" and active_version not in {old_version, failed_version}
        assert knowledge.search_knowledge(conn, kb_id, "evidence")[0]["index_version"] == active_version
        assert vector_store.list_document_chunks(base_url, collection, document["id"], version=old_version) == []


@pytest.mark.parametrize("multiple_bases", [False, True])
def test_search_survives_index_switch_during_qdrant_request(temp_db, monkeypatch, live_knowledge, multiple_bases):
    kb_id, _, _ = live_knowledge
    with temp_db.get_conn() as conn:
        document = knowledge.save_document(conn, kb_id, "race.txt", "text/plain", b"synthetic evidence")
        knowledge.run_ingestion_workflow(conn, document["id"])
        if multiple_bases:
            other = knowledge.save_document(conn, kb_id, "stable.txt", "text/plain", b"other evidence")
            knowledge.run_ingestion_workflow(conn, other["id"])
        old_version = knowledge.active_document_versions(conn, kb_id)[document["id"]]
        search = knowledge.search_chunks
        observed = []

        def switch_before_query(*args, **kwargs):
            observed.append(kwargs["active_versions"][document["id"]])
            if len(observed) == 1:
                # A separate connection commits the new index and removes the
                # old points after the reader has already selected its filter.
                with temp_db.get_conn() as writer:
                    knowledge.reindex_document(writer, document["id"], "fixed_size", 200, 0)
                    knowledge.run_ingestion_workflow(writer, document["id"])
            return search(*args, **kwargs)

        monkeypatch.setattr(knowledge, "search_chunks", switch_before_query)
        rows = (knowledge.search_knowledge_bases(conn, [kb_id], "evidence") if multiple_bases
                else knowledge.search_knowledge(conn, kb_id, "evidence"))
        current = knowledge.active_document_versions(conn, kb_id)[document["id"]]
        affected = [row for row in rows if row["document_id"] == document["id"]]
        assert affected, "an index switch must not silently omit existing evidence"
        assert current != old_version and affected[0]["index_version"] == current
        assert observed == [old_version, current]

