from __future__ import annotations

import hashlib
import shutil
import uuid
from pathlib import Path
from typing import Any

from app import database
from app.database import now_iso, row_to_dict
from app.task_queue import enqueue_task

from .chunking import chunk_pages
from .model_clients import embed_texts, rerank_documents
from .parsers import parse_document
from .schema import ensure_schema
from .vector_store import (
    delete_collection,
    delete_document_points,
    ensure_collection,
    qdrant_base_url,
    search_chunks,
    upsert_chunks,
)


INGEST_WORKFLOW_ID = "knowledge-document-ingest"
ALLOWED_SUFFIXES = {".pdf", ".docx", ".txt"}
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
        SELECT * FROM knowledge_documents
        WHERE knowledge_base_id = ?
        ORDER BY created_at DESC
        """,
        (knowledge_base_id,),
    ).fetchall()
    return [document_dict(row) for row in rows]


def save_document(
    conn: Any,
    knowledge_base_id: str,
    filename: str,
    content_type: str,
    content: bytes,
) -> dict[str, Any]:
    get_knowledge_base(conn, knowledge_base_id)
    safe_name = Path(filename or "document").name
    suffix = Path(safe_name).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise ValueError("仅支持 PDF、DOCX 和 TXT 文件")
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
            file_hash, status, chunk_count, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', 0, ?, ?)
        """,
        (
            document_id,
            knowledge_base_id,
            safe_name,
            content_type or "application/octet-stream",
            len(content),
            str(target),
            digest,
            current,
            current,
        ),
    )
    queue = enqueue_task(
        conn,
        source="knowledge",
        source_key=f"knowledge:{document_id}",
        workflow_id=INGEST_WORKFLOW_ID,
        payload={"document_id": document_id},
        priority=80,
        max_attempts=3,
    )
    result = document_dict(conn.execute("SELECT * FROM knowledge_documents WHERE id = ?", (document_id,)).fetchone())
    result["created"] = True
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
    conn.execute(
        "UPDATE knowledge_documents SET status = 'processing', error_message = NULL, updated_at = ? WHERE id = ?",
        (now_iso(), document_id),
    )
    conn.commit()

    try:
        pages = parse_document(row["storage_path"])
        chunks = chunk_pages(pages)
        if not chunks:
            raise ValueError("文档没有可建立索引的文字")
        vectors = embed_texts(conn, [item["text"] for item in chunks])
        if not vectors:
            raise ValueError("Embedding模型未返回向量")
        base_url = qdrant_base_url(get_module_config(conn))
        ensure_collection(base_url, row["vector_collection"], len(vectors[0]))
        delete_document_points(base_url, row["vector_collection"], document_id)
        upsert_chunks(base_url, row["vector_collection"], row["knowledge_base_id"], row_to_dict(row), chunks, vectors)
        conn.execute(
            """
            UPDATE knowledge_documents
            SET status = 'ready', chunk_count = ?, error_message = NULL, updated_at = ?
            WHERE id = ?
            """,
            (len(chunks), now_iso(), document_id),
        )
        conn.execute("UPDATE knowledge_bases SET updated_at = ? WHERE id = ?", (now_iso(), row["knowledge_base_id"]))
        conn.commit()
        return {"document_id": document_id, "status": "ready", "pages": len(pages), "chunks": len(chunks)}
    except Exception as exc:
        conn.execute(
            """
            UPDATE knowledge_documents
            SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ?
            """,
            (str(exc)[:1000], now_iso(), document_id),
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
        "SELECT COUNT(*) AS count FROM knowledge_documents WHERE knowledge_base_id = ? AND status = 'ready'",
        (knowledge_base_id,),
    ).fetchone()
    if not ready_documents or not ready_documents["count"]:
        return []
    vectors = embed_texts(conn, [clean_query])
    matches = search_chunks(
        qdrant_base_url(get_module_config(conn)),
        knowledge_base["vector_collection"],
        knowledge_base_id,
        vectors[0],
        limit=retrieve_limit,
    )
    return rerank_documents(conn, clean_query, matches, top_n=top_n)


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
               COUNT(CASE WHEN d.status = 'ready' THEN 1 END) AS ready_count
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
    if not searchable:
        return []

    vector = embed_texts(conn, [clean_query])[0]
    base_url = qdrant_base_url(get_module_config(conn))
    matches: list[dict[str, Any]] = []
    for row in searchable:
        rows_for_base = search_chunks(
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
    return rerank_documents(conn, clean_query, matches, top_n=top_n)


def get_module_config(conn: Any) -> dict[str, str]:
    return {
        row["key"]: row["value"]
        for row in conn.execute(
            "SELECT key, value FROM module_configs WHERE module_id = 'knowledge-base'"
        ).fetchall()
    }


def knowledge_base_dict(row: Any) -> dict[str, Any]:
    result = row_to_dict(row)
    for key in ("document_count", "ready_count", "chunk_count"):
        result[key] = int(result.get(key) or 0)
    return result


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
