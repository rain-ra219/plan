from __future__ import annotations

from typing import Any

from typing import Literal
from fastapi import Depends
from .auth import require_admin_request
from tools.knowledge_base import review
from tools.knowledge_base.service import enqueue_document_index
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ..database import get_conn
from ..operations import record
from tools.knowledge_base.parsers import DocumentParseError
from tools.knowledge_base.service import (
    create_knowledge_base,
    delete_document,
    delete_knowledge_base,
    get_document_chunks,
    list_documents,
    list_knowledge_bases,
    reindex_document,
    save_document,
)


router = APIRouter(dependencies=[Depends(require_admin_request)])


class KnowledgeBaseRequest(BaseModel):
    name: str
    description: str = ""


class ReindexDocumentRequest(BaseModel):
    chunk_strategy: str = "fixed_size"
    chunk_size: int = 800
    chunk_overlap: int = 120


@router.get("/api/knowledge-bases")
def get_knowledge_bases() -> list[dict[str, Any]]:
    with get_conn() as conn:
        return list_knowledge_bases(conn)


@router.post("/api/knowledge-bases")
def post_knowledge_base(payload: KnowledgeBaseRequest) -> dict[str, Any]:
    try:
        with get_conn() as conn:
            return create_knowledge_base(conn, payload.name, payload.description)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/api/knowledge-bases/{knowledge_base_id}")
def remove_knowledge_base(knowledge_base_id: str) -> dict[str, str]:
    try:
        with get_conn() as conn:
            delete_knowledge_base(conn, knowledge_base_id)
        return {"status": "deleted", "id": knowledge_base_id}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/knowledge-bases/{knowledge_base_id}/documents")
def get_documents(knowledge_base_id: str) -> list[dict[str, Any]]:
    try:
        with get_conn() as conn:
            return list_documents(conn, knowledge_base_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/knowledge-bases/{knowledge_base_id}/documents")
async def upload_document(
    knowledge_base_id: str,
    file: UploadFile = File(...),
    level: int = Form(..., ge=1, le=2),
    chunk_strategy: str = Form("fixed_size"),
    chunk_size: int = Form(800),
    chunk_overlap: int = Form(120),
) -> dict[str, Any]:
    try:
        content = await file.read(30 * 1024 * 1024 + 1)
        if len(content) > 30 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="单个文件不能超过 30MB")
        with get_conn() as conn:
            return save_document(
                conn,
                knowledge_base_id,
                file.filename or "document",
                file.content_type or "",
                content,
                chunk_strategy,
                chunk_size,
                chunk_overlap,
                review_level=level,
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/api/knowledge-documents/{document_id}")
def remove_document(document_id: str) -> dict[str, str]:
    try:
        with get_conn() as conn:
            delete_document(conn, document_id)
        return {"status": "deleted", "id": document_id}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/knowledge-documents/{document_id}/chunks")
def get_chunks(document_id: str) -> list[dict[str, Any]]:
    try:
        with get_conn() as conn:
            return get_document_chunks(conn, document_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/knowledge-documents/{document_id}/reindex")
def reindex(document_id: str, payload: ReindexDocumentRequest) -> dict[str, Any]:
    try:
        with get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            return reindex_document(
                conn,
                document_id,
                payload.chunk_strategy,
                payload.chunk_size,
                payload.chunk_overlap,
                review_required=True,
            )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class ReviewDecision(BaseModel):
    token: str
    level: Literal[1, 2]
    publish: bool = False


def document_row(conn, doc):
    row = conn.execute(
        "SELECT * FROM knowledge_documents WHERE id=?", (doc,)
    ).fetchone()
    if not row:
        raise HTTPException(404, "文档不存在")
    return row


def prepare(conn, row):
    try:
        return review.preview(conn, row)
    except (ValueError, OSError, RuntimeError) as exc:
        record("knowledge", "preview-failed")
        message = "无法解析原件，请检查文件是否完整、包含可读取的文字，再重新上传"
        if isinstance(exc, DocumentParseError) and row["filename"].lower().endswith((".xlsx", ".csv")):
            message = "请检查表头是否为空或重复，移除公式、隐藏行列和隐藏工作表后重新上传"
        raise HTTPException(409, message) from None


@router.get("/api/knowledge-documents/{document_id}/review")
def get_review(document_id: str):
    with get_conn() as conn:
        return prepare(conn, document_row(conn, document_id))


@router.post("/api/knowledge-documents/{document_id}/review")
def approve(document_id: str, payload: ReviewDecision):
    with get_conn() as conn:
        row = document_row(conn, document_id)
        view = prepare(conn, row)
        conn.execute("BEGIN IMMEDIATE")
        current = document_row(conn, document_id)
        data = review.state(conn, document_id)
        if (
            current["status"] in ("queued", "processing")
            or view["token"] != payload.token
            or current["index_version"] != row["index_version"]
            or view["providers"] != review.routes(conn)
            or view["events"] != data.get("events", [])
        ):
            record("knowledge", "review-conflict")
            raise HTTPException(409, "版本、状态或供应商已变化，请刷新后核对")
        allowed = ("embedding", "rerank", "text") if payload.publish else ("embedding",)
        if not all(k in view["providers"] for k in allowed):
            raise HTTPException(409, "请先配置对应的模型服务")
        version = current["index_version"] + 1
        reuse = review.reusable_index(conn, current, view["chunks"])
        if reuse:
            version = current["index_version"]
        else:
            conn.execute(
                "UPDATE knowledge_documents SET status='queued',index_version=?,chunk_count=0,error_message=NULL WHERE id=?",
                (version, document_id),
            )
            enqueue_document_index(conn, document_id, version, attempts=1)
        review.record(
            conn,
            document_id,
            "批准问答" if payload.publish else "仅批准索引",
            level=payload.level,
            version=version,
            approved=True,
            claimed=reuse,
            routes={k: view["providers"][k] for k in allowed},
            content=review.digest(view["chunks"]),
        )
        return {"status": "ready" if reuse else "queued"}


@router.post("/api/knowledge-documents/{document_id}/withdraw")
def withdraw(document_id: str):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = document_row(conn, document_id)
        review.stage(
            conn,
            document_id,
            review.state(conn, document_id).get("level", 2),
            row["index_version"] + 1,
            action="撤回授权",
        )
        conn.execute(
            "UPDATE knowledge_documents SET index_version=index_version+1 WHERE id=?",
            (document_id,),
        )
        return {"status": "review"}
