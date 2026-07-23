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


def list_document_chunks(
    base_url: str,
    collection: str,
    document_id: str,
) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    offset: Any = None
    seen_offsets: set[str] = set()

    while True:
        payload: dict[str, Any] = {
            "filter": {"must": [{"key": "document_id", "match": {"value": document_id}}]},
            "limit": 256,
            "with_payload": True,
            "with_vector": False,
        }
        if offset is not None:
            payload["offset"] = offset

        _, response = request_json(
            base_url,
            "POST",
            f"/collections/{collection}/points/scroll",
            payload,
        )
        result = response.get("result") if isinstance(response, dict) else None
        points = result.get("points") if isinstance(result, dict) else None
        if not isinstance(points, list):
            raise VectorStoreError("Qdrant片段列表格式错误")

        for point in points:
            point_payload = point.get("payload") if isinstance(point, dict) else None
            if not isinstance(point_payload, dict) or not point_payload.get("text"):
                continue
            text = str(point_payload["text"])
            chunks.append(
                {
                    "chunk_index": int(point_payload.get("chunk_index") or 0),
                    "page": int(point_payload.get("page") or 1),
                    "text": text,
                    "character_count": len(text),
                }
            )

        next_offset = result.get("next_page_offset")
        if next_offset is None:
            break
        offset_key = json.dumps(next_offset, sort_keys=True)
        if offset_key in seen_offsets:
            raise VectorStoreError("Qdrant片段分页游标重复")
        seen_offsets.add(offset_key)
        offset = next_offset

    return sorted(chunks, key=lambda item: item["chunk_index"])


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
