from __future__ import annotations

import uuid
from typing import Any

from app.database import from_json, get_model_profile_config, get_model_profile_config_by_id, now_iso, row_to_dict, to_json
from tools.knowledge_base.service import get_knowledge_base, search_knowledge
from tools.model_provider.service import generate_text

from .prompts import SYSTEM_PROMPT, build_prompt
from .schema import ensure_schema


def list_sessions(conn: Any) -> list[dict[str, Any]]:
    ensure_schema(conn)
    rows = conn.execute(
        """
        SELECT s.*, kb.name AS knowledge_base_name,
               (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id = s.id) AS message_count
        FROM chat_sessions s
        JOIN knowledge_bases kb ON kb.id = s.knowledge_base_id
        ORDER BY s.updated_at DESC
        LIMIT 100
        """
    ).fetchall()
    return [session_dict(row) for row in rows]


def get_messages(conn: Any, session_id: str) -> list[dict[str, Any]]:
    ensure_schema(conn)
    ensure_session(conn, session_id)
    rows = conn.execute(
        "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY created_at ASC",
        (session_id,),
    ).fetchall()
    return [message_dict(row) for row in rows]


def ask_knowledge_base(
    conn: Any,
    knowledge_base_id: str,
    question: str,
    *,
    session_id: str = "",
    model_profile_id: str = "",
) -> dict[str, Any]:
    ensure_schema(conn)
    get_knowledge_base(conn, knowledge_base_id)
    clean_question = question.strip()
    if not clean_question:
        raise ValueError("问题不能为空")
    session = ensure_or_create_session(conn, knowledge_base_id, clean_question, session_id)
    history = [
        {"role": item["role"], "content": item["content"]}
        for item in conn.execute(
            "SELECT role, content FROM chat_messages WHERE session_id = ? ORDER BY created_at DESC LIMIT 8",
            (session["id"],),
        ).fetchall()[::-1]
    ]
    sources = search_knowledge(conn, knowledge_base_id, clean_question, retrieve_limit=20, top_n=5)
    used_model = {"profileId": "", "profileName": "", "model": ""}
    if not sources:
        answer = "知识库中没有找到足够相关的资料，请先上传并完成文档处理。"
    else:
        model_config = (
            get_model_profile_config_by_id(conn, model_profile_id)
            if model_profile_id.strip()
            else get_model_profile_config(conn, "text")
        )
        if not model_config.get("apiKey") or not model_config.get("model"):
            raise ValueError("请先配置并启用 text 或 default 回答模型")
        used_model = model_config
        answer = generate_text(
            build_prompt(clean_question, history, sources),
            config=model_config,
            system=SYSTEM_PROMPT,
        )

    current = now_iso()
    user_message_id = f"msg_{uuid.uuid4().hex[:12]}"
    assistant_message_id = f"msg_{uuid.uuid4().hex[:12]}"
    conn.execute(
        "INSERT INTO chat_messages (id, session_id, role, content, sources_json, created_at) VALUES (?, ?, 'user', ?, '[]', ?)",
        (user_message_id, session["id"], clean_question, current),
    )
    conn.execute(
        """
        INSERT INTO chat_messages (
            id, session_id, role, content, sources_json,
            model_profile_id, model_profile_name, model_name, created_at
        ) VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?, ?)
        """,
        (
            assistant_message_id,
            session["id"],
            answer,
            to_json(sources),
            used_model.get("profileId", ""),
            used_model.get("profileName", ""),
            used_model.get("model", ""),
            current,
        ),
    )
    conn.execute("UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (current, session["id"]))
    return {
        "session": session_dict(conn.execute("SELECT * FROM chat_sessions WHERE id = ?", (session["id"],)).fetchone()),
        "user_message": message_dict(conn.execute("SELECT * FROM chat_messages WHERE id = ?", (user_message_id,)).fetchone()),
        "assistant_message": message_dict(conn.execute("SELECT * FROM chat_messages WHERE id = ?", (assistant_message_id,)).fetchone()),
    }


def delete_session(conn: Any, session_id: str) -> None:
    ensure_session(conn, session_id)
    conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))


def ensure_or_create_session(conn: Any, knowledge_base_id: str, question: str, session_id: str) -> dict[str, Any]:
    if session_id:
        session = ensure_session(conn, session_id)
        if session["knowledge_base_id"] != knowledge_base_id:
            raise ValueError("对话与所选知识库不一致")
        return session
    current = now_iso()
    session_id = f"chat_{uuid.uuid4().hex[:12]}"
    title = question[:30] + ("..." if len(question) > 30 else "")
    conn.execute(
        "INSERT INTO chat_sessions (id, knowledge_base_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (session_id, knowledge_base_id, title, current, current),
    )
    return row_to_dict(conn.execute("SELECT * FROM chat_sessions WHERE id = ?", (session_id,)).fetchone())


def ensure_session(conn: Any, session_id: str) -> dict[str, Any]:
    ensure_schema(conn)
    row = conn.execute("SELECT * FROM chat_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        raise ValueError("对话不存在")
    return row_to_dict(row)


def session_dict(row: Any) -> dict[str, Any]:
    result = row_to_dict(row)
    if "message_count" in result:
        result["message_count"] = int(result["message_count"] or 0)
    return result


def message_dict(row: Any) -> dict[str, Any]:
    result = row_to_dict(row)
    result["sources"] = from_json(result.pop("sources_json", "[]"), [])
    return result

