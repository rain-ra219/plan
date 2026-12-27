"""Document release gates. Only the reviewed version can reach a provider."""

from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
import json

from app.catalog import actor, load, save
from app.database import now_iso, get_model_profile_config
from .chunking import chunk_pages
from .parsers import parse_document

job_version = ContextVar("job_version", default=None)
ingesting = ContextVar("ingesting", default=None)


def digest(value):
    return sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def profile(config):
    return digest(
        [
            config.get(k)
            for k in ("profileId", "baseUrl", "model", "purpose", "authMode")
        ]
    )


def routes(conn):
    configs = {}
    for use in ("embedding", "rerank", "text"):
        if use == "text":
            config = get_model_profile_config(conn, "text")
        else:
            from .model_clients import exact_model_profile, KnowledgeModelError

            try:
                config = exact_model_profile(conn, use)
            except KnowledgeModelError:
                continue
        if config.get("apiKey") and config.get("model") and config.get("baseUrl"):
            configs[use] = dict(
                key=profile(config),
                model=config["model"],
                host=urlsplit(config["baseUrl"]).hostname,
            )
    return configs


def state(conn, doc):
    return load(conn, "review." + doc, {})


def record(conn, doc, action, **updates):
    data = state(conn, doc)
    data.update(updates)
    data["revision"] = data.get("revision", 0) + 1
    event = dict(
        action=action,
        actor=(actor.get() or ["worker"])[0],
        at=now_iso(),
        version=data.get("version"),
        level=data.get("level"),
        routes=data.get("routes", {}),
    )
    data["events"] = [event, *data.get("events", [])][:20]
    save(conn, "review." + doc, data)


def stage(conn, doc, level, version, action="待审核"):
    conn.execute(
        "UPDATE knowledge_documents SET status='review',chunk_count=0,error_message=NULL WHERE id=?",
        (doc,),
    )
    record(
        conn,
        doc,
        action,
        level=level,
        version=version,
        approved=False,
        routes={},
        claimed=False,
    )


def preview(conn, row):
    path = Path(row["storage_path"])
    if sha256(path.read_bytes()).hexdigest() != row["file_hash"]:
        raise ValueError("文件内容已改变，请重新上传")
    chunks = chunk_pages(
        parse_document(str(path)),
        strategy=row["chunk_strategy"],
        chunk_size=int(row["chunk_size"]),
        overlap=int(row["chunk_overlap"]),
    )
    if not chunks:
        raise ValueError("没有可供审核的文本")
    data = state(conn, row["id"])
    providers = routes(conn)
    signature = digest(
        [
            row["id"],
            row["file_hash"],
            row["index_version"],
            data.get("revision"),
            providers,
            chunks,
        ]
    )
    return dict(
        token=signature,
        chunks=chunks,
        providers=providers,
        level=data.get("level", 2),
        events=data.get("events", []),
        approved=data.get("approved", False),
    )


def check(conn, doc, use, config):
    data = state(conn, doc)
    row = conn.execute(
        "SELECT status,index_version FROM knowledge_documents WHERE id=?", (doc,)
    ).fetchone()
    validate(row, data, use, config)


def validate(row, data, use, config):
    if not (
        row
        and data.get("approved")
        and data.get("version") == row["index_version"]
        and data.get("routes", {}).get(use, {}).get("key") == profile(config)
        and row["status"] == ("processing" if use == "embedding" else "ready")
    ):
        raise PermissionError("资料或模型授权已变化，请管理员重新审核")


def candidates(conn, base):
    # Load all approval snapshots with their document versions in one statement.
    rows = conn.execute(
        """
        SELECT d.id,d.status,d.index_version,d.active_index_version,a.value
        FROM knowledge_documents d LEFT JOIN app_settings a
        ON a.key='plan.v11.review.' || d.id
        WHERE d.knowledge_base_id=? AND (d.status='ready' OR d.chunk_count>0)
    """,
        (base,),
    )
    for row in rows:
        data = json.loads(row["value"]) if row["value"] else {}
        if not data or "text" in data.get("routes", {}):
            yield row, data


def check_chat(conn, bases, config):
    verified = {}
    current = None
    for base in bases:
        for row, data in candidates(conn, base):
            validate(row, data, "text", config)
            if current is None:
                current = routes(conn)
            if data["routes"] != current:
                raise PermissionError("模型配置已变更，请重新审核")
            verified[row["id"]] = data["revision"]
    return verified


def claim(conn, row, chunks):
    doc = row["id"]
    data = state(conn, doc)
    if not data:
        # Older jobs have no release record. The real embedding client denies them.
        return
    conn.execute("BEGIN IMMEDIATE")
    data = state(conn, doc)
    if (
        not data.get("approved")
        or data.get("claimed")
        or data["version"] != row["index_version"]
        or data["content"] != digest(chunks)
    ):
        raise PermissionError("索引任务需要人工核对后重新放行")
    record(conn, doc, "开始索引", claimed=True)
    conn.commit()


def reusable_index(conn, row, chunks):
    """Keep citation identifiers only for a matching, complete local generation."""
    from .model_clients import embedding_signature

    if (
        row["status"] != "ready"
        or not row["active_index_version"]
        or not row["embedding_signature"]
        or row["embedding_signature"] != embedding_signature(conn)
        or row["chunk_count"] != len(chunks)
    ):
        return False
    records = conn.execute(
        "SELECT chunk_index,page,content FROM knowledge_chunks WHERE document_id=? ORDER BY chunk_index",
        (row["id"],),
    )
    return [(r["chunk_index"], r["page"], r["content"]) for r in records] == [
        (c["index"], c["page"], c["text"]) for c in chunks
    ]
