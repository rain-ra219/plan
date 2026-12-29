"""Recheck the sources of a saved conversation against current grants."""

from app.database import from_json
from tools.knowledge_base.review import approved_generation
from .mcp_tools import list_chat_tools


def session_sources(conn, session):
    rows = conn.execute(
        "SELECT sources_json FROM chat_messages WHERE session_id = ?", (session["id"],)
    )
    return [source for row in rows for source in from_json(row["sources_json"], [])]


def session_scope(conn, session, sources=None):
    scope = set(from_json(session.get("knowledge_scope_json", "[]"), []))
    scope.add(session["knowledge_base_id"])
    # Sessions created before scope tracking still carry citations.
    if sources is None:
        sources = session_sources(conn, session)
    scope.update(
        str(s["knowledge_base_id"]) for s in sources if s.get("knowledge_base_id")
    )
    return scope


def tools_allowed(conn, user_id, sources, *, lookup=list_chat_tools):
    required = {
        (s.get("server_id"), s.get("tool_name"))
        for s in sources
        if s.get("source_type") == "mcp"
    }
    if not required:
        return True
    return required.issubset(
        {
            (tool["server_id"], tool["name"])
            for tool in lookup(conn, user_id=user_id)
        }
    )


def released_documents(conn, sources):
    # Each cited version must still match. Missing or stale documents block the session.
    ids = list({s["document_id"] for s in sources if s.get("document_id")})
    versions = {}
    for offset in range(0, len(ids), 400):
        batch = ids[offset : offset + 400]
        placeholders = ",".join("?" for _ in batch)
        rows = conn.execute(
            f"""
            SELECT d.id,d.status,d.index_version,d.active_index_version,d.knowledge_base_id,a.value
            FROM knowledge_documents d LEFT JOIN app_settings a
            ON a.key='plan.v11.review.' || d.id
            WHERE d.id IN ({placeholders})
        """,
            batch,
        )
        for row in rows:
            if not approved_generation(row, from_json(row["value"], {})):
                return None
            versions[row["id"]] = (
                row["active_index_version"],
                row["knowledge_base_id"],
            )
    if len(versions) != len(ids):
        return None
    for source in sources:
        doc = source.get("document_id")
        if doc and source.get("index_version") != versions[doc][0]:
            return None
    return {base for _, base in versions.values()}


def session_scope_allowed(conn, session, user_id):
    if session["user_id"] != user_id:
        return False
    user = session.get("_page_user") or conn.execute(
        "SELECT role, enabled FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if not user or not user["enabled"]:
        return False
    sources = session["_page_sources"] if "_page_sources" in session else session_sources(conn, session)
    cited_bases = released_documents(conn, sources)
    if cited_bases is None:
        return False
    if user["role"] == "admin":
        return True
    from app.routers.users import user_knowledge_base_ids

    required = session_scope(conn, session, sources) | cited_bases
    return required.issubset(user_knowledge_base_ids(conn, user_id)) and tools_allowed(
        conn, user_id, sources
    )
