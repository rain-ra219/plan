from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..database import get_conn
from tools.rag_chat.service import ask_knowledge_base, delete_session, get_messages, list_sessions


router = APIRouter()


class ChatRequest(BaseModel):
    knowledgeBaseId: str
    modelProfileId: str = ""
    content: str
    sessionId: str = ""


@router.get("/api/chat/sessions")
def get_chat_sessions() -> list[dict[str, Any]]:
    with get_conn() as conn:
        return list_sessions(conn)


@router.get("/api/chat/sessions/{session_id}/messages")
def get_chat_messages(session_id: str) -> list[dict[str, Any]]:
    try:
        with get_conn() as conn:
            return get_messages(conn, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/chat/messages")
def post_chat_message(payload: ChatRequest) -> dict[str, Any]:
    try:
        with get_conn() as conn:
            return ask_knowledge_base(
                conn,
                payload.knowledgeBaseId,
                payload.content,
                session_id=payload.sessionId,
                model_profile_id=payload.modelProfileId,
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.delete("/api/chat/sessions/{session_id}")
def remove_chat_session(session_id: str) -> dict[str, str]:
    try:
        with get_conn() as conn:
            delete_session(conn, session_id)
        return {"status": "deleted", "id": session_id}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

