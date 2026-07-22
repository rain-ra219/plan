from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from ..database import get_conn
from tools.knowledge_base.service import (
    create_knowledge_base,
    delete_document,
    delete_knowledge_base,
    list_documents,
    list_knowledge_bases,
    save_document,
)


router = APIRouter()


class KnowledgeBaseRequest(BaseModel):
    name: str
    description: str = ""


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
) -> dict[str, Any]:
    try:
        content = await file.read()
        with get_conn() as conn:
            return save_document(conn, knowledge_base_id, file.filename or "document", file.content_type or "", content)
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

