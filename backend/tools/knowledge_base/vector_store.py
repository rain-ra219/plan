from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from typing import Any


class VectorStoreError(RuntimeError):
    pass


def qdrant_base_url(config: dict[str, str] | None = None) -> str:
    configured = (config or {}).get("qdrantBaseUrl", "").strip()
    return (configured or os.getenv("QDRANT_BASE_URL", "http://127.0.0.1:6333")).rstrip("/")


def ensure_collection(base_url: str, collection: str, vector_size: int) -> None:
    status, _ = request_json(base_url, "GET", f"/collections/{collection}", allow_not_found=True)
    if status == 200:
        return
    request_json(
        base_url,
        "PUT",
        f"/collections/{collection}",
        {"vectors": {"size": vector_size, "distance": "Cosine"}},
    )


def upsert_chunks(
    base_url: str,
    collection: str,
    knowledge_base_id: str,
    document: dict[str, Any],
    chunks: list[dict[str, Any]],
    vectors: list[list[float]],
) -> None:
    if len(chunks) != len(vectors):
        raise VectorStoreError("文本片段与向量数量不一致")
    points = []
    for chunk, vector in zip(chunks, vectors):
        point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{document['id']}:{chunk['index']}"))
        points.append(
            {
                "id": point_id,
                "vector": vector,
                "payload": {
                    "knowledge_base_id": knowledge_base_id,
                    "document_id": document["id"],
                    "filename": document["filename"],
                    "page": chunk["page"],
                    "chunk_index": chunk["index"],
                    "text": chunk["text"],
                },
            }
        )
    for start in range(0, len(points), 64):
        request_json(
            base_url,
            "PUT",
            f"/collections/{collection}/points?wait=true",
            {"points": points[start : start + 64]},
        )


def search_chunks(
    base_url: str,
    collection: str,
    knowledge_base_id: str,
    vector: list[float],
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    _, result = request_json(
        base_url,
        "POST",
        f"/collections/{collection}/points/search",
        {
            "vector": vector,
            "limit": min(max(limit, 1), 50),
            "with_payload": True,
            "filter": {"must": [{"key": "knowledge_base_id", "match": {"value": knowledge_base_id}}]},
        },
    )
    rows = result.get("result") if isinstance(result, dict) else None
    if not isinstance(rows, list):
        raise VectorStoreError("Qdrant检索结果格式错误")
    matches: list[dict[str, Any]] = []
    for row in rows:
        payload = row.get("payload") if isinstance(row, dict) else None
        if not isinstance(payload, dict) or not payload.get("text"):
            continue
        matches.append({**payload, "vector_score": float(row.get("score", 0))})
    return matches


def delete_document_points(base_url: str, collection: str, document_id: str) -> None:
    request_json(
        base_url,
        "POST",
        f"/collections/{collection}/points/delete?wait=true",
        {"filter": {"must": [{"key": "document_id", "match": {"value": document_id}}]}},
        allow_not_found=True,
    )


def delete_collection(base_url: str, collection: str) -> None:
    request_json(base_url, "DELETE", f"/collections/{collection}", allow_not_found=True)


def request_json(
    base_url: str,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    *,
    allow_not_found: bool = False,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        base_url.rstrip("/") + path,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            return response.status, json.loads(body.decode("utf-8")) if body else {}
    except urllib.error.HTTPError as exc:
        if allow_not_found and exc.code == 404:
            return 404, {}
        detail = exc.read().decode("utf-8", errors="replace")
        raise VectorStoreError(f"Qdrant HTTP {exc.code}: {detail[:500]}") from exc
    except urllib.error.URLError as exc:
        raise VectorStoreError(f"Qdrant连接失败：{exc.reason}") from exc

