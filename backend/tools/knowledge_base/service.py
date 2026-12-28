from __future__ import annotations

import hashlib
import logging
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from app import database
from app.database import now_iso, row_to_dict
from app.task_queue import LeaseLostError, assert_current_lease, enqueue_task

from . import review
from .chunking import chunk_pages, normalize_chunk_settings
from .model_clients import embed_texts, embedding_signature, rerank_documents
from .parsers import DocumentParseError, parse_document
from app.operations import record as record_operation
from .schema import ensure_schema
from .vector_store import (
    VectorStoreError,
    delete_collection,
    delete_document_points,
    ensure_collection,
    list_document_chunks as load_document_chunks,
    qdrant_base_url,
    search_chunks,
    upsert_chunks,
)


INGEST_WORKFLOW_ID = "knowledge-document-ingest"
ALLOWED_SUFFIXES = {".pdf", ".docx", ".txt", ".csv", ".xlsx"}
MAX_FILE_SIZE = 30 * 1024 * 1024


def list_knowledge_bases(conn: Any) -> list[dict[str, Any]]:
    ensure_schema(conn)
    rows = conn.execute(
        """
        SELECT kb.*,
               COUNT(d.id) AS document_count,
               COALESCE(SUM(CASE WHEN d.status = 'ready' THEN 1 ELSE 0 END), 0) AS ready_count,
               COALESCE(SUM(d.chunk_count), 0) AS chunk_count
        FROM knowledge_bases kb
        LEFT JOIN knowledge_documents d ON d.knowledge_base_id = kb.id
        GROUP BY kb.id
        ORDER BY kb.updated_at DESC
        """
    ).fetchall()
    return [knowledge_base_dict(row) for row in rows]


def get_knowledge_base(conn: Any, knowledge_base_id: str) -> dict[str, Any]:
    ensure_schema(conn)
    row = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (knowledge_base_id,)).fetchone()
    if not row:
        raise ValueError("知识库不存在")
    return row_to_dict(row)


def create_knowledge_base(conn: Any, name: str, description: str = "") -> dict[str, Any]:
    ensure_schema(conn)
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("知识库名称不能为空")
    current = now_iso()
    knowledge_base_id = f"kb_{uuid.uuid4().hex[:12]}"
    collection = f"kb_{uuid.uuid4().hex}"
    conn.execute(
        """
        INSERT INTO knowledge_bases (
            id, name, description, vector_collection, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'ready', ?, ?)
        """,
        (knowledge_base_id, clean_name, description.strip(), collection, current, current),
    )
    return get_knowledge_base(conn, knowledge_base_id)


def delete_knowledge_base(conn: Any, knowledge_base_id: str) -> None:
    knowledge_base = get_knowledge_base(conn, knowledge_base_id)
    config = get_module_config(conn)
    delete_collection(qdrant_base_url(config), knowledge_base["vector_collection"])
    root = knowledge_storage_root() / knowledge_base_id
    if root.exists():
        shutil.rmtree(root)
    conn.execute("DELETE FROM knowledge_bases WHERE id = ?", (knowledge_base_id,))


def list_documents(conn: Any, knowledge_base_id: str) -> list[dict[str, Any]]:
    get_knowledge_base(conn, knowledge_base_id)
    rows = conn.execute(
        """
        SELECT d.*, a.value AS review_json FROM knowledge_documents d
        LEFT JOIN app_settings a ON a.key = 'plan.v11.review.' || d.id
        WHERE d.knowledge_base_id = ?
        ORDER BY d.created_at DESC, d.id DESC
        """,
        (knowledge_base_id,),
    ).fetchall()
    current = review.routes(conn) if rows else {}
    documents = []
    for row in rows:
        doc = document_dict(row)
        data = database.from_json(doc.pop("review_json"), {})
        doc["level"] = data.get("level")
        doc["review_state"], doc["access"] = review.release_summary(doc, data, current)
        documents.append(doc)
    return documents


def get_document_chunks(conn: Any, document_id: str) -> list[dict[str, Any]]:
    ensure_schema(conn)
    row = conn.execute(
        """
        SELECT d.*, kb.vector_collection
        FROM knowledge_documents d
        JOIN knowledge_bases kb ON kb.id = d.knowledge_base_id
        WHERE d.id = ?
        """,
        (document_id,),
    ).fetchone()
    if not row:
        raise LookupError("知识库文档不存在")
    if row["status"] != "ready":
        raise ValueError("文档尚未处理完成")
    stored = conn.execute(
        """
        SELECT chunk_index, page, content AS text, char_count AS character_count
        FROM knowledge_chunks
        WHERE document_id = ?
        ORDER BY chunk_index
        """,
        (document_id,),
    ).fetchall()
    if stored:
        return [row_to_dict(item) for item in stored]

    version_options = {"version": int(row["active_index_version"])} if row["active_index_version"] else {}
    legacy_chunks = load_document_chunks(
        qdrant_base_url(get_module_config(conn)), row["vector_collection"], document_id, **version_options
    )
    if legacy_chunks:
        replace_chunk_records(conn, row["knowledge_base_id"], document_id, legacy_chunks)
        conn.commit()
    return legacy_chunks


def save_document(
    conn: Any,
    knowledge_base_id: str,
    filename: str,
    content_type: str,
    content: bytes,
    chunk_strategy: str = "fixed_size",
    chunk_size: int = 800,
    chunk_overlap: int = 120,
    review_level: int | None = None,
) -> dict[str, Any]:
    get_knowledge_base(conn, knowledge_base_id)
    chunk_strategy, chunk_size, chunk_overlap = normalize_chunk_settings(
        chunk_strategy, chunk_size, chunk_overlap
    )
    safe_name = Path(filename or "document").name
    suffix = Path(safe_name).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise ValueError("仅支持 PDF、DOCX、TXT、CSV 和 XLSX 文件")
    if suffix in (".csv",".xlsx") and len(content)>5*1024**2:
        raise ValueError("表格最大 5 MB")
    if not content:
        raise ValueError("上传文件为空")
    if len(content) > MAX_FILE_SIZE:
        raise ValueError("单个文件不能超过30MB")

    digest = hashlib.sha256(content).hexdigest()
    existing = conn.execute(
        """
        SELECT * FROM knowledge_documents
        WHERE knowledge_base_id = ? AND file_hash = ? AND status != 'failed'
        ORDER BY created_at DESC LIMIT 1
        """,
        (knowledge_base_id, digest),
    ).fetchone()
    if existing:
        result = document_dict(existing)
        result["created"] = False
        return result

    document_id = f"doc_{uuid.uuid4().hex[:12]}"
    folder = knowledge_storage_root() / knowledge_base_id
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{document_id}{suffix}"
    target.write_bytes(content)
    current = now_iso()
    conn.execute(
        """
        INSERT INTO knowledge_documents (
            id, knowledge_base_id, filename, content_type, size_bytes, storage_path,
            file_hash, status, chunk_count, chunk_strategy, chunk_size, chunk_overlap,
            index_version, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', 0, ?, ?, ?, 1, ?, ?)
        """,
        (
            document_id,
            knowledge_base_id,
            safe_name,
            content_type or "application/octet-stream",
            len(content),
            str(target),
            digest,
            chunk_strategy,
            chunk_size,
            chunk_overlap,
            current,
            current,
        ),
    )
    if review_level is not None:
        review.stage(conn,document_id,review_level,1)
        queue = {"id":None}
    else:
        queue = enqueue_document_index(conn, document_id, 1)
    result = document_dict(conn.execute("SELECT * FROM knowledge_documents WHERE id = ?", (document_id,)).fetchone())
    result["created"] = True
    result["queue_task_id"] = queue["id"]
    return result


def reindex_document(
    conn: Any,
    document_id: str,
    chunk_strategy: str,
    chunk_size: int,
    chunk_overlap: int,
    *, review_required: bool = False,
) -> dict[str, Any]:
    ensure_schema(conn)
    chunk_strategy, chunk_size, chunk_overlap = normalize_chunk_settings(
        chunk_strategy, chunk_size, chunk_overlap
    )
    row = conn.execute("SELECT * FROM knowledge_documents WHERE id = ?", (document_id,)).fetchone()
    if not row:
        raise LookupError("知识库文档不存在")
    if row["status"] in {"queued", "processing"}:
        raise ValueError("文档正在处理，请完成后再重新索引")

    next_version = int(row["index_version"] or 1) + 1
    conn.execute(
        """
        UPDATE knowledge_documents
        SET chunk_strategy = ?, chunk_size = ?, chunk_overlap = ?, index_version = ?,
            status = 'queued', error_message = NULL, updated_at = ?
        WHERE id = ?
        """,
        (chunk_strategy, chunk_size, chunk_overlap, next_version, now_iso(), document_id),
    )
    if review_required or review.state(conn,document_id):
        review.stage(conn,document_id,review.state(conn,document_id).get("level",2),next_version)
        queue = {"id":None}
    else:
        queue = enqueue_document_index(conn, document_id, next_version)
    result = document_dict(conn.execute("SELECT * FROM knowledge_documents WHERE id = ?", (document_id,)).fetchone())
    result["queue_task_id"] = queue["id"]
    return result


def delete_document(conn: Any, document_id: str) -> None:
    ensure_schema(conn)
    row = conn.execute(
        """
        SELECT d.*, kb.vector_collection
        FROM knowledge_documents d
        JOIN knowledge_bases kb ON kb.id = d.knowledge_base_id
        WHERE d.id = ?
        """,
        (document_id,),
    ).fetchone()
    if not row:
        raise ValueError("知识库文档不存在")
    if row["active_index_version"] or row["chunk_count"]:
        delete_document_points(qdrant_base_url(get_module_config(conn)), row["vector_collection"], document_id)
    safe_unlink(Path(row["storage_path"]))
    conn.execute("DELETE FROM knowledge_documents WHERE id = ?", (document_id,))


def run_ingestion_workflow(conn: Any, document_id: str) -> dict[str, Any]:
    ensure_schema(conn)
    row = conn.execute(
        """
        SELECT d.*, kb.vector_collection
        FROM knowledge_documents d
        JOIN knowledge_bases kb ON kb.id = d.knowledge_base_id
        WHERE d.id = ?
        """,
        (document_id,),
    ).fetchone()
    if not row:
        raise ValueError("知识库文档不存在")
    if review.job_version.get() not in (None,row["index_version"]):
        raise ValueError("索引版本已失效")
    managed = review.state(conn,document_id)
    if managed and (row["status"]!="queued" or not managed.get("approved") or managed.get("claimed")):
        raise ValueError("索引已暂停或已执行，请先人工核对")
    changed=conn.execute(
        "UPDATE knowledge_documents SET status = 'processing', error_message = NULL, updated_at = ? WHERE id = ? AND index_version=? AND status=?",
        (now_iso(), document_id,row["index_version"],row["status"]),
    )
    if not changed.rowcount:
        raise ValueError("索引状态已变更")
    conn.commit()

    build_version = int(uuid.uuid4().hex[:15], 16)
    try:
        signature = embedding_signature(conn)
        base_signature = get_knowledge_base(conn, row["knowledge_base_id"])["embedding_signature"]
        if base_signature and base_signature != signature:
            raise ValueError("Embedding 模型已变更，请恢复原模型或新建知识库后重新入库")
        pages = parse_document(row["storage_path"])
        chunks = chunk_pages(
            pages,
            strategy=row["chunk_strategy"],
            chunk_size=int(row["chunk_size"]),
            overlap=int(row["chunk_overlap"]),
        )
        if not chunks:
            raise ValueError("文档没有可建立索引的文字")
        review.claim(conn,row,chunks)
        token = review.ingesting.set(document_id)
        try:
            vectors = embed_texts(conn, [item["text"] for item in chunks])
        finally:
            review.ingesting.reset(token)
        if not vectors:
            raise ValueError("Embedding模型未返回向量")
        base_url = qdrant_base_url(get_module_config(conn))
        ensure_collection(base_url, row["vector_collection"], len(vectors[0]))
        # Stage a fresh generation. Neither a partial batch nor a stale worker
        # can overwrite the active points. Qdrant wait=true acknowledges writes.
        document = {**row_to_dict(row), "index_version": build_version}
        upsert_chunks(base_url, row["vector_collection"], row["knowledge_base_id"], document, chunks, vectors)
        conn.execute("BEGIN IMMEDIATE")
        assert_current_lease(conn)
        latest = conn.execute("SELECT index_version FROM knowledge_documents WHERE id=?", (document_id,)).fetchone()
        if not latest or latest["index_version"] != row["index_version"]:
            raise LeaseLostError("文档索引任务已被新的版本替代")
        if managed and not review.state(conn,document_id).get("approved"):
            raise LeaseLostError("审批已撤销")
        replace_chunk_records(conn, row["knowledge_base_id"], document_id, chunks)
        conn.execute(
            """
            UPDATE knowledge_documents
            SET status = 'ready', chunk_count = ?, active_index_version = ?, embedding_signature = ?, error_message = NULL, updated_at = ?
            WHERE id = ?
            """,
            (len(chunks), build_version, signature, now_iso(), document_id),
        )
        conn.execute("UPDATE knowledge_bases SET embedding_signature = ?, updated_at = ? WHERE id = ?", (signature, now_iso(), row["knowledge_base_id"]))
        conn.commit()
        # Cleanup is best effort after the commit. Failure leaves unreachable
        # old points, never an unavailable active index.
        try:
            delete_document_points(base_url, row["vector_collection"], document_id, version=int(row["active_index_version"]))
        except Exception:
            logging.getLogger(__name__).warning("Old vector cleanup pending for %s", document_id)
        return {"document_id": document_id, "status": "ready", "pages": len(pages), "chunks": len(chunks)}
    except Exception as exc:
        conn.rollback()
        if isinstance(exc, LeaseLostError):
            raise
        if managed and not review.state(conn,document_id).get("approved"):
            raise
        category, message = document_failure(exc)
        record_operation("knowledge", category)
        fallback_status = "ready" if int(row["chunk_count"] or 0) > 0 else "failed"
        conn.execute(
            """
            UPDATE knowledge_documents
            SET status = ?, error_message = ?, updated_at = ? WHERE id = ? AND index_version=?
            """,
            (fallback_status, message, now_iso(), document_id,row["index_version"]),
        )
        conn.commit()
        raise


def search_knowledge(
    conn: Any,
    knowledge_base_id: str,
    query: str,
    *,
    retrieve_limit: int = 20,
    top_n: int = 5,
) -> list[dict[str, Any]]:
    knowledge_base = get_knowledge_base(conn, knowledge_base_id)
    clean_query = query.strip()
    if not clean_query:
        return []
    ready_documents = conn.execute(
        "SELECT COUNT(*) AS count FROM knowledge_documents WHERE knowledge_base_id = ? AND (status = 'ready' OR chunk_count > 0)",
        (knowledge_base_id,),
    ).fetchone()
    if not ready_documents or not ready_documents["count"] or not active_document_versions(conn,knowledge_base_id):
        return []
    check_embedding_compatibility(conn, knowledge_base_id)
    vectors = embed_texts(conn, [clean_query])
    matches = search_active_chunks(
        conn,
        qdrant_base_url(get_module_config(conn)),
        knowledge_base["vector_collection"],
        knowledge_base_id,
        vectors[0],
        limit=retrieve_limit,
    )
    return filter_relevant(rerank_documents(conn, clean_query, matches, top_n=top_n))


def search_knowledge_bases(
    conn: Any,
    knowledge_base_ids: list[str],
    query: str,
    *,
    retrieve_limit: int = 20,
    top_n: int = 5,
) -> list[dict[str, Any]]:
    clean_query = query.strip()
    unique_ids = list(dict.fromkeys(item.strip() for item in knowledge_base_ids if item.strip()))
    if not clean_query or not unique_ids:
        return []

    placeholders = ",".join("?" for _ in unique_ids)
    rows = conn.execute(
        f"""
        SELECT kb.id, kb.name, kb.vector_collection,
               COUNT(CASE WHEN d.status = 'ready' OR d.chunk_count > 0 THEN 1 END) AS ready_count
        FROM knowledge_bases kb
        LEFT JOIN knowledge_documents d ON d.knowledge_base_id = kb.id
        WHERE kb.id IN ({placeholders})
        GROUP BY kb.id
        """,
        unique_ids,
    ).fetchall()
    if len(rows) != len(unique_ids):
        raise ValueError("知识库不存在")
    searchable = [row for row in rows if int(row["ready_count"] or 0) > 0]
    searchable = [base for base in searchable if active_document_versions(conn,base["id"])]
    if not searchable:
        return []
    for row in searchable:
        check_embedding_compatibility(conn, row["id"])

    vector = embed_texts(conn, [clean_query])[0]
    base_url = qdrant_base_url(get_module_config(conn))
    matches: list[dict[str, Any]] = []
    for row in searchable:
        rows_for_base = search_active_chunks(
            conn,
            base_url,
            row["vector_collection"],
            row["id"],
            vector,
            limit=retrieve_limit,
        )
        matches.extend(
            {**match, "knowledge_base_name": row["name"]}
            for match in rows_for_base
        )
    return filter_relevant(rerank_documents(conn, clean_query, matches, top_n=top_n))


def search_active_chunks(
    conn: Any,
    base_url: str,
    collection: str,
    knowledge_base_id: str,
    vector: list[float],
    *,
    limit: int,
) -> list[dict[str, Any]]:
    # A writer may publish a new generation and remove old points while this
    # reader is waiting on Qdrant. Recheck even nonempty results: another
    # document might still match while the replaced document disappears.
    for _ in range(3):
        versions = active_document_versions(conn, knowledge_base_id)
        matches = search_chunks(base_url, collection, knowledge_base_id, vector,
                                limit=limit, active_versions=versions)
        if active_document_versions(conn, knowledge_base_id) == versions:
            return matches
    raise VectorStoreError("知识库索引正在连续更新，请稍后重试")


def check_embedding_compatibility(conn: Any, knowledge_base_id: str) -> None:
    signature = embedding_signature(conn)
    if signature and any(row["embedding_signature"] != signature for row,_ in review.candidates(conn,knowledge_base_id)):
        raise ValueError("知识库索引与当前 Embedding 模型不一致，旧索引请重新索引，切换模型请创建新知识库")


def filter_relevant(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    value = os.getenv("RAG_MIN_RERANK_SCORE", "").strip()
    if not value:
        return matches
    try:
        threshold = float(value)
    except ValueError as exc:
        raise ValueError("RAG_MIN_RERANK_SCORE 必须是经开发集校准的数值") from exc
    return [match for match in matches if float(match.get("rerank_score", float('-inf'))) >= threshold]


def active_document_versions(conn: Any, knowledge_base_id: str) -> dict[str, int]:
    return {
        row["id"]: int(row["active_index_version"])
        for row,_ in review.candidates(conn,knowledge_base_id)
    }


def get_module_config(conn: Any) -> dict[str, str]:
    return {
        row["key"]: row["value"]
        for row in conn.execute(
            "SELECT key, value FROM module_configs WHERE module_id = 'knowledge-base'"
        ).fetchall()
    }


def enqueue_document_index(conn: Any, document_id: str, index_version: int, attempts=3) -> dict[str, Any]:
    return enqueue_task(
        conn,
        source="knowledge",
        source_key=f"knowledge:{document_id}:v{index_version}",
        workflow_id=INGEST_WORKFLOW_ID,
        payload={"document_id": document_id, "index_version": index_version},
        priority=80,
        max_attempts=attempts,
    )


def replace_chunk_records(
    conn: Any,
    knowledge_base_id: str,
    document_id: str,
    chunks: list[dict[str, Any]],
) -> None:
    current = now_iso()
    conn.execute("DELETE FROM knowledge_chunks WHERE document_id = ?", (document_id,))
    conn.executemany(
        """
        INSERT INTO knowledge_chunks (
            id, knowledge_base_id, document_id, chunk_index, page, content,
            char_count, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                chunk_record_id(document_id, int(item.get("index", item.get("chunk_index", 0)))),
                knowledge_base_id,
                document_id,
                int(item.get("index", item.get("chunk_index", 0))),
                int(item.get("page") or 1),
                str(item.get("text") or ""),
                len(str(item.get("text") or "")),
                current,
                current,
            )
            for item in chunks
        ],
    )


def chunk_record_id(document_id: str, chunk_index: int) -> str:
    value = uuid.uuid5(uuid.NAMESPACE_URL, f"{document_id}:{chunk_index}")
    return f"chunk_{value.hex}"


def knowledge_base_dict(row: Any) -> dict[str, Any]:
    result = row_to_dict(row)
    for key in ("document_count", "ready_count", "chunk_count"):
        result[key] = int(result.get(key) or 0)
    return result


def document_failure(error):
    # Never persist provider responses, local paths or raw exception text.
    if isinstance(error, PermissionError):
        return "approval-changed", "文档或模型授权已变更，请重新审核"
    if isinstance(error, (FileNotFoundError, DocumentParseError)):
        return "parse-failed", "原件无法读取，请检查格式和内容，表格请移除公式和隐藏行列"
    if isinstance(error, VectorStoreError):
        return "storage-failed", "索引存储服务异常，请先检查服务和已有索引"
    return "index-failed", "索引未完成，请核对模型配置、预算和调用记录后再试"


def document_dict(row: Any) -> dict[str, Any]:
    result = row_to_dict(row)
    result.pop("storage_path", None)
    result.pop("file_hash", None)
    return result


def knowledge_storage_root() -> Path:
    return database.STORAGE_DIR / "knowledge"


def safe_unlink(path: Path) -> None:
    root = knowledge_storage_root().resolve()
    resolved = path.resolve()
    if resolved == root or root not in resolved.parents:
        raise ValueError("知识库文件路径不安全")
    resolved.unlink(missing_ok=True)
