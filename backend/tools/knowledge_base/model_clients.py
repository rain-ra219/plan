from __future__ import annotations

import json
import hashlib
import math
from typing import Any

from . import review
from app.database import model_profile_config
from app.telemetry import record_usage
from tools.model_provider.service import post_json


class KnowledgeModelError(RuntimeError):
    pass


def embedding_signature(conn: Any) -> str:
    row = conn.execute("""SELECT base_url, model FROM model_profiles
        WHERE enabled=1 AND lower(purpose)='embedding' ORDER BY is_default DESC, updated_at DESC LIMIT 1""").fetchone()
    if not row:
        return ""  # embed_texts raises the actionable missing-model error.
    identity = f"{str(row['base_url']).rstrip('/')}|{row['model']}"
    return hashlib.sha256(identity.encode()).hexdigest()


def exact_model_profile(conn: Any, purpose: str) -> dict[str, str]:
    row = conn.execute(
        """
        SELECT * FROM model_profiles
        WHERE enabled = 1 AND lower(purpose) = ?
        ORDER BY is_default DESC, updated_at DESC
        LIMIT 1
        """,
        (purpose.strip().lower(),),
    ).fetchone()
    if not row:
        raise KnowledgeModelError(f"请先在模型配置中新增并启用 {purpose} 模型")
    config = model_profile_config(row)
    if not config.get("apiKey") or not config.get("baseUrl") or not config.get("model"):
        raise KnowledgeModelError(f"{purpose} 模型配置不完整")
    return config


def embed_texts(conn: Any, texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    config = exact_model_profile(conn, "embedding")
    vectors: list[list[float]] = []
    for start in range(0, len(texts), 32):
        if doc := review.ingesting.get():
            review.check(conn,doc,"embedding",config)
        batch = texts[start : start + 32]
        payload = {"model": config["model"], "input": batch, "encoding_format": "float"}
        body = post_json(
            model_endpoint(config["baseUrl"], "embeddings"),
            payload,
            config["apiKey"],
            config.get("authMode", "bearer"),
        )
        result = json.loads(body.decode("utf-8", errors="replace"))
        record_usage(config["model"], result.get("usage"))
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, list) or len(data) != len(batch):
            raise KnowledgeModelError("Embedding API返回数量不一致")
        ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
        for item in ordered:
            vector = item.get("embedding") if isinstance(item, dict) else None
            if not isinstance(vector, list) or not vector:
                raise KnowledgeModelError("Embedding API未返回有效向量")
            normalized = [float(value) for value in vector]
            if not all(math.isfinite(value) for value in normalized) or (vectors and len(normalized) != len(vectors[0])):
                raise KnowledgeModelError("Embedding 向量包含非有限值或维度不一致")
            vectors.append(normalized)
    return vectors


def rerank_documents(
    conn: Any,
    query: str,
    documents: list[dict[str, Any]],
    *,
    top_n: int = 5,
) -> list[dict[str, Any]]:
    if not documents:
        return []
    config = exact_model_profile(conn, "rerank")
    for item in documents:
        doc=item.get("document_id")
        if not doc:
            raise PermissionError("检索片段缺少来源")
        review.check(conn,doc,"rerank",config)
        current=conn.execute("SELECT active_index_version FROM knowledge_documents WHERE id=?",(doc,)).fetchone()
        if not current or current["active_index_version"]!=item.get("index_version"):
            raise PermissionError("检索内容已过期")
    payload = {
        "model": config["model"],
        "query": query,
        "documents": [item["text"] for item in documents],
        "top_n": min(max(top_n, 1), len(documents)),
        "return_documents": False,
    }
    body = post_json(
        model_endpoint(config["baseUrl"], "rerank"),
        payload,
        config["apiKey"],
        config.get("authMode", "bearer"),
    )
    result = json.loads(body.decode("utf-8", errors="replace"))
    record_usage(config["model"], result.get("usage"))
    rows = result.get("results") if isinstance(result, dict) else None
    if not isinstance(rows, list):
        raise KnowledgeModelError("Rerank API未返回results")
    ranked: list[dict[str, Any]] = []
    for row in rows:
        index = int(row.get("index", -1)) if isinstance(row, dict) else -1
        if 0 <= index < len(documents):
            item = dict(documents[index])
            item["rerank_score"] = float(row.get("relevance_score", row.get("score", 0)))
            ranked.append(item)
    return ranked[:top_n]


def model_endpoint(base_url: str, operation: str) -> str:
    clean = str(base_url or "https://api.siliconflow.cn/v1").strip().rstrip("/")
    suffix = f"/{operation}"
    if clean.endswith(suffix):
        return clean
    marker = "/v1/"
    if marker in clean:
        clean = clean.split(marker, 1)[0] + "/v1"
    return clean + suffix

