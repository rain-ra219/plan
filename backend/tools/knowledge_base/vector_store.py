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
    status, existing = request_json(base_url, "GET", f"/collections/{collection}", allow_not_found=True)
    if status == 200:
        size = existing.get("result", {}).get("config", {}).get("params", {}).get("vectors", {}).get("size")
        if size != vector_size:
            raise VectorStoreError(f"向量维度不匹配：索引 {size}，当前模型 {vector_size}，请新建知识库后重建")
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
    version = int(document.get("index_version", 0))
    for chunk, vector in zip(chunks, vectors):
        point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{document['id']}:v{version}:{chunk['index']}"))
        points.append(
            {
                "id": point_id,
                "vector": vector,
                "payload": {
                    "knowledge_base_id": knowledge_base_id,
                    "document_id": document["id"],
                    "index_version": version,
                    "filename": document["filename"],
                    "page": chunk["page"],
                    "chunk_index": chunk["index"],
                    "text": chunk["text"],
                },
            }
        )
        if len(points) == 64:
            request_json(base_url, "PUT", f"/collections/{collection}/points?wait=true", {"points": points})
            points = []
    if points:
        request_json(base_url, "PUT", f"/collections/{collection}/points?wait=true", {"points": points})


def search_chunks(
    base_url: str,
    collection: str,
    knowledge_base_id: str,
    vector: list[float],
    *,
    limit: int = 20,
    active_versions: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    if active_versions == {}:
        return []
    query_filter: dict[str, Any] = {"must": [{"key": "knowledge_base_id", "match": {"value": knowledge_base_id}}]}
    if active_versions is not None:
        query_filter["should"] = [document_version_filter(doc_id, version) for doc_id, version in active_versions.items()]
    _, result = request_json(
        base_url,
        "POST",
        f"/collections/{collection}/points/search",
        {
            "vector": vector,
            "limit": min(max(limit, 1), 50),
            "with_payload": True,
            "filter": query_filter,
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
    *,
    version: int = 0,
) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    offset: Any = None
    seen_offsets: set[str] = set()

    while True:
        payload: dict[str, Any] = {
            "filter": document_version_filter(document_id, version),
            "limit": 256,
            "with_payload": ["chunk_index", "page", "text"],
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


def document_version_filter(document_id: str, version: int) -> dict[str, Any]:
    version_filter = ({"key": "index_version", "match": {"value": version}} if version else
                      {"should": [{"is_empty": {"key": "index_version"}}, {"key": "index_version", "match": {"value": 0}}]})
    return {"must": [{"key": "document_id", "match": {"value": document_id}}, version_filter]}


def delete_document_points(base_url: str, collection: str, document_id: str, *, version: int | None = None) -> None:
    request_json(
        base_url,
        "POST",
        f"/collections/{collection}/points/delete?wait=true",
        {"filter": document_version_filter(document_id, version) if version is not None else
         {"must": [{"key": "document_id", "match": {"value": document_id}}]}},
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
