from __future__ import annotations

import uuid
from typing import Any

from app.database import from_json, get_model_profile_config, get_model_profile_config_by_id, now_iso, row_to_dict, to_json
from app.telemetry import record, stage, traced_chat
from tools.knowledge_base.service import get_knowledge_base, search_knowledge, search_knowledge_bases
from tools.model_provider.service import generate_text

from .mcp_tools import ROUTER_VERSION, collect_mcp_sources, list_chat_tools, pending_tool, route_question
from .prompts import PROMPT_VERSION, SYSTEM_PROMPT, bounded_sources, build_prompt, citation_check, retrieval_query
from .schema import ensure_schema


def list_sessions(
    conn: Any,
    user_id: str,
    knowledge_base_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    return session_page(conn, user_id, knowledge_base_ids, limit=100)["items"]


def session_page(conn, user_id, bases, *, limit=30, query="", before="", before_id=""):
    """Scan past revoked rows without exposing their IDs or counting them as results."""
    ensure_schema(conn)
    items = []
    if bases is not None and not bases:
        return {"items": [], "next": None}
    filters = ["s.user_id = ?"]
    values = [user_id]
    if bases is not None:
        filters.append("s.knowledge_base_id IN (" + ",".join("?" for _ in bases) + ")")
        values.extend(bases)
    if query.strip():
        filters.append("LOWER(s.title) LIKE LOWER(?) ESCAPE '!'")
        values.append("%" + query.strip().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%")
    while True:
        seek = " AND (s.updated_at < ? OR (s.updated_at = ? AND s.id < ?))" if before else ""
        args = values + ([before, before, before_id] if before else [])
        rows = conn.execute(f"""
            SELECT s.*, kb.name AS knowledge_base_name,
                   (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id=s.id) AS message_count
            FROM chat_sessions s JOIN knowledge_bases kb ON kb.id=s.knowledge_base_id
            WHERE {" AND ".join(filters)}{seek}
            ORDER BY s.updated_at DESC, s.id DESC LIMIT 100
        """, args).fetchall()
        for row in rows:
            if not session_scope_allowed(conn, row_to_dict(row), user_id):
                continue
            if len(items) == limit:
                last = items[-1]
                return {"items": items, "next": {"before": last["updated_at"], "before_id": last["id"]}}
            items.append(session_dict(row))
        if len(rows) < 100:
            return {"items": items, "next": None}
        before, before_id = rows[-1]["updated_at"], rows[-1]["id"]


def get_messages(conn: Any, session_id: str, user_id: str) -> list[dict[str, Any]]:
    ensure_schema(conn)
    ensure_session(conn, session_id, user_id)
    rows = conn.execute(
        "SELECT m.*, t.summary_json FROM chat_messages m LEFT JOIN chat_traces t ON t.id=m.trace_id WHERE m.session_id = ? AND m.user_id = ? ORDER BY m.created_at ASC, m.rowid ASC",
        (session_id, user_id),
    ).fetchall()
    return [message_dict(row) for row in rows]


@traced_chat
def ask_knowledge_base(
    conn: Any,
    knowledge_base_id: str,
    question: str,
    *,
    user_id: str,
    session_id: str = "",
    model_profile_id: str = "",
    knowledge_base_ids: list[str] | None = None,
    tool_inputs: dict[str, Any] | None = None,
    cancel_tool: bool = False,
) -> dict[str, Any]:
    ensure_schema(conn)
    get_knowledge_base(conn, knowledge_base_id)
    clean_question = question.strip()
    if not clean_question:
        raise ValueError("问题不能为空")
    if len(clean_question) > 8000:
        raise ValueError("问题不能超过 8000 个字符")
    session = ensure_or_create_session(conn, user_id, knowledge_base_id, clean_question, session_id)
    history = [
        {"role": item["role"], "content": item["content"]}
        for item in conn.execute(
            "SELECT role, content FROM chat_messages WHERE session_id = ? AND user_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 8",
            (session["id"], user_id),
        ).fetchall()[::-1]
    ]
    search_scope = list(dict.fromkeys(knowledge_base_ids or [knowledge_base_id]))
    if knowledge_base_id not in search_scope:
        raise ValueError("对话知识库不在用户权限范围内")
    for allowed_knowledge_base_id in search_scope:
        get_knowledge_base(conn, allowed_knowledge_base_id)
    old_scope = session_scope(conn, session)
    session["knowledge_scope_json"] = to_json(sorted(old_scope | set(search_scope)))
    if not session_scope_allowed(conn, session, user_id):
        raise PermissionError("知识库权限已变更，请新建对话")
    conn.execute("UPDATE chat_sessions SET knowledge_scope_json = ? WHERE id = ?", (session["knowledge_scope_json"], session["id"]))
    # Never hold a SQLite write transaction across model/network calls.
    conn.commit()
    record("prompt_version", PROMPT_VERSION)
    record("router_version", ROUTER_VERSION)
    record("knowledge_base_ids", search_scope)
    mcp_tools = list_chat_tools(conn, user_id=user_id)
    pending = pending_tool(conn, session["id"])
    effective_question = pending.get("question") or clean_question
    model_config = (
        get_model_profile_config_by_id(conn, model_profile_id)
        if model_profile_id.strip()
        else get_model_profile_config(conn, "text")
    )
    from app.agents import attach_agent
    persona, agent_check = attach_agent(conn,user_id,model_config,search_scope)
    from tools.knowledge_base import review
    approved=review.check_chat(conn,old_scope | set(search_scope),model_config)
    def check_scope():
        agent_check()
        if approved!=review.check_chat(conn,old_scope | set(search_scope),model_config):
            raise PermissionError("问答期间文档授权已变化，请重新提问")
    if any(conn.execute("SELECT 1 FROM knowledge_documents WHERE knowledge_base_id=? LIMIT 1",(base,)).fetchone() for base in old_scope | set(search_scope)):
        model_config.pop("_fallback",None)
    check_scope()
    from app.enterprise import published
    from app.prompt_library import render
    company = published(conn) if persona else {}
    if persona and not old_scope.issubset(set(search_scope)):
        raise PermissionError("历史会话包含未经批准的资料，请新建对话")
    model_ready = bool(model_config.get("apiKey") and model_config.get("model"))
    used_model = {"profileId": "", "profileName": "", "model": ""}
    if cancel_tool:
        plan = {"route": "cancel"}
    elif pending:
        plan = {"route": pending.get("route", "tool"), "toolName": pending["name"],
                "serverId": pending["server_id"], "arguments": pending["arguments"]}
    elif tool_inputs is not None:
        raise ValueError("没有等待补充参数的工具请求")
    elif model_ready:
        check_scope()
        with stage("routing"):
            planner = generate_text
            if persona:
                def planner(prompt, *, config, system):
                    guidance = render(company, "KNOWLEDGE_TOOL_DESCRIPTION")
                    return generate_text(prompt,config=config,system=persona+"\n"+guidance+"\n"+system)
            plan = route_question(clean_question, history, model_config, mcp_tools, planner)
        used_model = model_config
    elif not mcp_tools:
        # Keep an unconfigured empty knowledge base useful without a model call.
        plan = {"route": "knowledge"}
    else:
        raise ValueError("请先配置并启用 text 或 default 回答模型")
    check_scope()
    route = plan["route"]
    record("routing", {"route": route, "resumed": bool(pending),
                       "tool_name": plan.get("toolName", ""), "server_id": plan.get("serverId", "")})

    tool_sources = []
    if route in {"tool", "hybrid", "cancel"}:
        # Recheck the allowlist after the potentially slow model planning call.
        mcp_tools = list_chat_tools(conn, user_id=user_id)
        with stage("tool_call"):
            tool_sources = collect_mcp_sources(
                conn, mcp_tools, decision=plan, question=effective_question,
                session_id=session["id"], tool_inputs=tool_inputs, cancel_tool=cancel_tool,
            )
        conn.commit()
    awaiting_input = any(item.get("status") == "input_required" for item in tool_sources)
    knowledge_sources = []
    retrieval_failed = False
    record("retrieval_status", "skipped")
    if route in {"knowledge", "hybrid"} and not awaiting_input:
        check_scope()
        query = retrieval_query(effective_question, history)
        record("query_rewritten", query != effective_question)
        try:
            with stage("retrieval"):
                knowledge_sources = (
                    search_knowledge(conn, knowledge_base_id, query, retrieve_limit=20, top_n=5)
                    if len(search_scope) == 1
                    else search_knowledge_bases(conn, search_scope, query, retrieve_limit=20, top_n=5)
                )
            record("retrieval_status", "success" if knowledge_sources else "empty")
        except PermissionError:
            raise
        except Exception as exc:
            # A document service failure must not discard an independently obtained tool result.
            retrieval_failed = True
            record("retrieval_status", "failed")
            record("retrieval_error_type", type(exc).__name__)
    record("evidence", [{key: item[key] for key in ("document_id", "chunk_index", "index_version", "vector_score", "rerank_score") if key in item} for item in knowledge_sources])
    sources = bounded_sources([*knowledge_sources, *tool_sources])
    if route == "cancel":
        answer = "已取消本次工具查询。"
    elif route == "direct":
        answer = "你好！我可以帮你查询知识库资料和已授权的业务数据，请告诉我具体问题。"
        direct = render(company, "SYSTEM_CHAT")
        if direct and model_ready:
            with stage("answer"):
                check_scope()
                answer = generate_text(clean_question, config=model_config,
                    system=persona+"\n"+direct+"\n仅处理闲聊与用户给定文本。无检索和执行结果，不能声称已查询、已记忆或已办理。")
                check_scope()
    elif route == "clarify":
        answer = "请说明需要查询的具体事项，并提供已知的编号或日期范围。我只能依据知识库资料和已授权工具返回的数据回答。"
    elif route == "unavailable":
        answer = "本次未能可靠判断查询路径，尚未执行知识检索或业务查询。请重新提问或稍后再试。"
    elif awaiting_input:
        answer = "查询还需要补充信息，请填写下方表单后继续。"
    elif any(item.get("status") == "failed" for item in tool_sources):
        answer = "本次业务工具查询失败，未取得可用的业务结果，因此无法据此作出结论。请稍后重试；下方文档资料仍可单独查看。"
    elif retrieval_failed and not tool_sources:
        answer = "本次知识库检索暂不可用，尚未取得可核实的文档依据。请稍后重试或联系管理员检查索引与模型配置。"
    elif not sources:
        answer = "知识库中没有找到足够相关的资料，无法据此回答；请补充资料或换一种问法。"
    else:
        if not model_ready:
            raise ValueError("请先配置并启用 text 或 default 回答模型")
        used_model = model_config
        missing_knowledge = route == "hybrid" and not knowledge_sources
        prompt = build_prompt(effective_question, history, sources, knowledge_unavailable=missing_knowledge)
        record("prompt_bytes", len(prompt.encode("utf-8")))
        with stage("answer"):
            check_scope()
            if persona and tool_sources:
                allowed={(t["server_id"],t["name"]) for t in list_chat_tools(conn,user_id=user_id)}
                if any(s.get("source_type")=="mcp" and (s.get("server_id"),s.get("tool_name")) not in allowed for s in tool_sources):
                    raise PermissionError("工具授权已变更")
            answer = generate_text(prompt, config=model_config, system="\n".join(filter(None, [persona, render(company, "KB_ANSWER"), SYSTEM_PROMPT])))
        if missing_knowledge:
            answer = "未取得所需的知识库依据，以下仅提供工具可核实的数据，涉及文档规则的判断暂无法完成。\n\n" + answer
        check = citation_check(answer, len(sources))
        record("citation_check", check)
        if check["invalid"]:
            answer = "本轮回答的引用编号校验未通过，无法可靠展示结论。请重新提问或查看下方原始资料。"

    # Permissions may have changed while a slow provider was responding.
    conn.execute("BEGIN IMMEDIATE")
    check_scope()
    ensure_session(conn, session["id"], user_id)
    allowed_tools = {(item["server_id"], item["name"]) for item in list_chat_tools(conn, user_id=user_id)}
    if any(item.get("source_type") == "mcp" and (item.get("server_id"), item.get("tool_name")) not in allowed_tools for item in sources):
        raise PermissionError("回答生成期间工具权限发生变化，请重新查询")
    current = now_iso()
    user_message_id = f"msg_{uuid.uuid4().hex[:12]}"
    assistant_message_id = f"msg_{uuid.uuid4().hex[:12]}"
    conn.execute(
        "INSERT INTO chat_messages (id, session_id, user_id, role, content, sources_json, created_at) VALUES (?, ?, ?, 'user', ?, '[]', ?)",
        (user_message_id, session["id"], user_id, clean_question, current),
    )
    conn.execute(
        """
        INSERT INTO chat_messages (
            id, session_id, user_id, role, content, sources_json,
            model_profile_id, model_profile_name, model_name, created_at
        ) VALUES (?, ?, ?, 'assistant', ?, ?, ?, ?, ?, ?)
        """,
        (
            assistant_message_id,
            session["id"],
            user_id,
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


def delete_session(conn: Any, session_id: str, user_id: str) -> None:
    ensure_session(conn, session_id, user_id)
    conn.execute("DELETE FROM chat_sessions WHERE id = ? AND user_id = ?", (session_id, user_id))


def rename_session(conn: Any, session_id: str, user_id: str, title: str) -> dict[str, Any]:
    ensure_session(conn, session_id, user_id)
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("对话名称不能为空")
    conn.execute(
        "UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ? AND user_id = ?",
        (clean_title[:80], now_iso(), session_id, user_id),
    )
    return row_to_dict(conn.execute("SELECT * FROM chat_sessions WHERE id = ?", (session_id,)).fetchone())


def ensure_or_create_session(
    conn: Any,
    user_id: str,
    knowledge_base_id: str,
    question: str,
    session_id: str,
) -> dict[str, Any]:
    if session_id:
        session = ensure_session(conn, session_id, user_id)
        if session["knowledge_base_id"] != knowledge_base_id:
            raise ValueError("对话与所选知识库不一致")
        return session
    current = now_iso()
    session_id = f"chat_{uuid.uuid4().hex[:12]}"
    title = question[:30] + ("..." if len(question) > 30 else "")
    conn.execute(
        "INSERT INTO chat_sessions (id, user_id, knowledge_base_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (session_id, user_id, knowledge_base_id, title, current, current),
    )
    return row_to_dict(conn.execute("SELECT * FROM chat_sessions WHERE id = ?", (session_id,)).fetchone())


def ensure_session(conn: Any, session_id: str, user_id: str) -> dict[str, Any]:
    ensure_schema(conn)
    row = conn.execute(
        "SELECT * FROM chat_sessions WHERE id = ? AND user_id = ?",
        (session_id, user_id),
    ).fetchone()
    if not row:
        raise ValueError("对话不存在")
    if not session_scope_allowed(conn, row_to_dict(row), user_id):
        raise PermissionError("知识库权限已变更，该历史对话不可继续访问，请新建对话")
    return row_to_dict(row)


def session_scope(conn: Any, session: dict[str, Any]) -> set[str]:
    scope = set(from_json(session.get("knowledge_scope_json", "[]"), []))
    scope.add(session["knowledge_base_id"])
    # Backfill dependencies for sessions created before scope tracking existed.
    for row in conn.execute("SELECT sources_json FROM chat_messages WHERE session_id = ?", (session["id"],)):
        scope.update(str(s["knowledge_base_id"]) for s in from_json(row["sources_json"], []) if s.get("knowledge_base_id"))
    return scope


def session_scope_allowed(conn: Any, session: dict[str, Any], user_id: str) -> bool:
    user = conn.execute("SELECT role, enabled FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user or not user["enabled"]:
        return False
    from tools.knowledge_base.review import state
    for message in conn.execute("SELECT sources_json FROM chat_messages WHERE session_id=?", (session["id"],)):
        for citation in from_json(message["sources_json"],[]):
            doc=citation.get("document_id")
            if not doc:
                continue
            release=state(conn,doc)
            current=conn.execute("SELECT status,active_index_version FROM knowledge_documents WHERE id=?",(doc,)).fetchone()
            if not current or current["status"]!="ready" or "text" not in release.get("routes",{}) or citation.get("index_version")!=current["active_index_version"]:
                return False
    if user["role"] == "admin":
        return True
    from app.routers.users import user_knowledge_base_ids
    if not session_scope(conn, session).issubset(set(user_knowledge_base_ids(conn, user_id))):
        return False
    allowed_tools = {(tool["server_id"], tool["name"]) for tool in list_chat_tools(conn, user_id=user_id)}
    for row in conn.execute("SELECT sources_json FROM chat_messages WHERE session_id=?", (session["id"],)):
        for source in from_json(row["sources_json"], []):
            if source.get("source_type") == "mcp" and (source.get("server_id"), source.get("tool_name")) not in allowed_tools:
                return False
    return True


def session_dict(row: Any) -> dict[str, Any]:
    result = row_to_dict(row)
    result.pop("pending_tool_json", None)
    if "message_count" in result:
        result["message_count"] = int(result["message_count"] or 0)
    return result


def message_dict(row: Any) -> dict[str, Any]:
    result = row_to_dict(row)
    result["sources"] = from_json(result.pop("sources_json", "[]"), [])
    if "summary_json" in result:
        result["trace"] = from_json(result.pop("summary_json"), {})
    return result
