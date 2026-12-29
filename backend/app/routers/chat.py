from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, Field

from ..auth import ROLE_USER
from ..agents import agent_info
from ..prompt_library import actions
from ..catalog import catalog, policy, TEAMS
from ..chat_limits import ChatLimitError, StorageUnavailable
from ..database import get_conn
from .users import public_chat_settings_dict, resolve_public_chat_settings, user_knowledge_base_ids
from tools.rag_chat.service import (
    ask_knowledge_base,
    delete_session,
    get_messages,
    list_sessions,
    session_page,
    rename_session,
)


router = APIRouter()


class ChatRequest(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    sessionId: str = ""
    knowledgeBaseId: str = ""
    modelProfileId: str = ""
    toolInputs: dict[str, Any] | None = None
    cancelTool: bool = False
    cloudConsent: bool = False


class RenameSessionRequest(BaseModel):
    title: str = ""


def request_user_id(request: Request) -> str:
    user_id = getattr(request.state, "user_id", "")
    if not user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return user_id


def all_knowledge_base_ids(conn: Any) -> list[str]:
    from tools.knowledge_base.schema import ensure_schema as ensure_knowledge_schema

    ensure_knowledge_schema(conn)
    return [str(row["id"]) for row in conn.execute("SELECT id FROM knowledge_bases ORDER BY updated_at DESC").fetchall()]


def chat_access_scope(conn: Any, request: Request, *, require_ready: bool = True) -> tuple[list[str], str]:
    user_id = request_user_id(request)
    if getattr(request.state, "user_role", "") == ROLE_USER:
        if require_ready:
            return resolve_public_chat_settings(conn, user_id)
        settings = public_chat_settings_dict(conn)
        model_profile_id = settings["modelProfileId"] or (
            settings["models"][0]["id"] if settings["models"] else ""
        )
        return user_knowledge_base_ids(conn, user_id), model_profile_id
    settings = public_chat_settings_dict(conn)
    model_profile_id = settings["modelProfileId"] or (
        settings["models"][0]["id"] if settings["models"] else ""
    )
    return all_knowledge_base_ids(conn), model_profile_id


def ensure_session_access(conn: Any, session_id: str, knowledge_base_ids: list[str]) -> str:
    from tools.rag_chat.schema import ensure_schema as ensure_chat_schema

    ensure_chat_schema(conn)
    row = conn.execute(
        "SELECT knowledge_base_id FROM chat_sessions WHERE id = ?",
        (session_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="对话不存在")
    knowledge_base_id = str(row["knowledge_base_id"])
    if knowledge_base_id not in knowledge_base_ids:
        raise HTTPException(status_code=403, detail="你已无权访问该对话所关联的知识库")
    return knowledge_base_id


@router.get("/api/chat/access")
def get_chat_access(request: Request) -> dict[str, Any]:
    with get_conn() as conn:
        knowledge_base_ids, model_profile_id = chat_access_scope(conn, request, require_ready=False)
        names: list[str] = []
        if knowledge_base_ids:
            placeholders = ",".join("?" for _ in knowledge_base_ids)
            names = [
                str(row["name"])
                for row in conn.execute(
                    f"SELECT name FROM knowledge_bases WHERE id IN ({placeholders}) ORDER BY updated_at DESC",
                    knowledge_base_ids,
                ).fetchall()
            ]
        return {
            "agent": agent_info(conn, request_user_id(request)),
            "manual": catalog(conn, {
                "role": request.state.user_role,
                "department": getattr(request.state, "department", ""),
            }),
            "hasKnowledgeBaseAccess": bool(knowledge_base_ids),
            "knowledgeBaseCount": len(knowledge_base_ids),
            "knowledgeBaseNames": names,
            "modelConfigured": bool(model_profile_id),
        }


@router.get("/api/chat/models")
def get_chat_models(request: Request) -> list[dict[str, Any]]:
    request_user_id(request)
    with get_conn() as conn:
        return public_chat_settings_dict(conn)["models"]


class SessionSearch(BaseModel):
    q: str = Field("", max_length=120)
    before: str = Field("", max_length=64)
    before_id: str = Field("", max_length=128)


@router.post("/api/chat/sessions/search")
def search_sessions(payload: SessionSearch, request: Request):
    # Keep titles out of reverse-proxy URL logs.
    return get_chat_sessions(request, True, payload.q, payload.before, payload.before_id)


@router.get("/api/chat/sessions")
def get_chat_sessions(
    request: Request, page: bool = False, q: str = Query("", max_length=120),
    before: str = Query("", max_length=64), before_id: str = Query("", max_length=128),
) -> Any:
    if bool(before) != bool(before_id):
        raise HTTPException(422, "分页参数不完整")
    with get_conn() as conn:
        knowledge_base_ids, _ = chat_access_scope(conn, request, require_ready=False)
        if page or q or before:
            return session_page(conn, request_user_id(request), knowledge_base_ids,
                                query=q, before=before, before_id=before_id)
        return list_sessions(conn, request_user_id(request), knowledge_base_ids)


@router.get("/api/chat/sessions/{session_id}/messages")
def get_chat_messages(session_id: str, request: Request) -> list[dict[str, Any]]:
    try:
        with get_conn() as conn:
            knowledge_base_ids, _ = chat_access_scope(conn, request, require_ready=False)
            ensure_session_access(conn, session_id, knowledge_base_ids)
            return get_messages(conn, session_id, request_user_id(request))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/chat/messages")
def post_chat_message(payload: ChatRequest, request: Request) -> dict[str, Any]:
    if payload.content.strip().startswith("查内部产品"):
        raise HTTPException(400,"请切换到本地助手查询内部产品")
    try:
        with get_conn() as conn:
            knowledge_base_id = payload.knowledgeBaseId
            model_profile_id = payload.modelProfileId
            if getattr(request.state, "user_role", "") == ROLE_USER:
                knowledge_base_ids, model_profile_id = chat_access_scope(conn, request)
                team = getattr(request.state,"department","")
                if team in TEAMS:
                    rules = policy(conn,team)
                    if not rules["cloud"] or not payload.cloudConsent:
                        raise HTTPException(403,"请先取得部门外发授权并确认本次使用云端模型")
                    knowledge_base_ids = [k for k in knowledge_base_ids if k in rules.get("cloudBases",[])]
                    if not knowledge_base_ids:
                        raise HTTPException(403,"当前账号没有已获外发授权的资料")
                knowledge_base_id = (
                    ensure_session_access(conn, payload.sessionId, knowledge_base_ids)
                    if payload.sessionId
                    else knowledge_base_ids[0]
                )
            else:
                knowledge_base_ids = [knowledge_base_id] if knowledge_base_id else all_knowledge_base_ids(conn)
                if not model_profile_id:
                    _, model_profile_id = chat_access_scope(conn, request, require_ready=False)
                knowledge_base_id = (
                    ensure_session_access(conn, payload.sessionId, knowledge_base_ids)
                    if payload.sessionId
                    else (knowledge_base_ids[0] if knowledge_base_ids else "")
                )
            if not knowledge_base_id:
                raise HTTPException(status_code=400, detail="请选择知识库")
            return ask_knowledge_base(
                conn,
                knowledge_base_id,
                payload.content,
                user_id=request_user_id(request),
                session_id=payload.sessionId,
                model_profile_id=model_profile_id,
                knowledge_base_ids=knowledge_base_ids,
                tool_inputs=payload.toolInputs,
                cancel_tool=payload.cancelTool,
            )
    except HTTPException:
        raise
    except StorageUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ChatLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        raise HTTPException(status_code=502, detail="问答服务未完成，请检查模型服务及调用记录后再试") from None


@router.put("/api/chat/sessions/{session_id}")
def update_chat_session(session_id: str, payload: RenameSessionRequest, request: Request) -> dict[str, Any]:
    try:
        with get_conn() as conn:
            return rename_session(conn, session_id, request_user_id(request), payload.title)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/api/chat/sessions/{session_id}")
def remove_chat_session(session_id: str, request: Request) -> dict[str, str]:
    try:
        with get_conn() as conn:
            delete_session(conn, session_id, request_user_id(request))
        return {"status": "deleted", "id": session_id}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

@router.post("/api/chat/sessions/{sid}/assist")
def assist(sid: str, payload: actions.Action, request: Request):
    try:
        with get_conn() as conn:
            _, model_id = chat_access_scope(conn, request)
            return actions.run(conn, request_user_id(request), sid, payload, model_id)
    except ChatLimitError as exc:
        raise HTTPException(429, str(exc)) from exc
    except StorageUnavailable as exc:
        raise HTTPException(503, "问答服务暂不可用") from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(400, "会话不可用或模型未配置") from exc
    except Exception as exc:
        raise HTTPException(502, "整理未完成，请检查模型服务") from exc
