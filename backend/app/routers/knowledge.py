from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ..database import get_conn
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


router = APIRouter()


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
            return reindex_document(
                conn,
                document_id,
                payload.chunk_strategy,
                payload.chunk_size,
                payload.chunk_overlap,
            )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
