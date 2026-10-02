from __future__ import annotations

from typing import Any

from app.auth import BOOTSTRAP_ADMIN_ID, ensure_auth_schema
from tools.knowledge_base.schema import ensure_schema as ensure_knowledge_schema


def ensure_schema(conn: Any) -> None:
    if "trace_id" in {row[1] for row in conn.execute("PRAGMA table_info(chat_messages)")}:
        return
    ensure_auth_schema(conn)
    ensure_knowledge_schema(conn)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS chat_sessions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'user_admin',
            knowledge_base_id TEXT NOT NULL,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS chat_messages (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            user_id TEXT NOT NULL DEFAULT 'user_admin',
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            sources_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            FOREIGN KEY(session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_chat_messages_session_created
        ON chat_messages(session_id, created_at);

        """
    )
    session_columns = {row["name"] for row in conn.execute("PRAGMA table_info(chat_sessions)").fetchall()}
    if "user_id" not in session_columns:
        conn.execute(
            f"ALTER TABLE chat_sessions ADD COLUMN user_id TEXT NOT NULL DEFAULT '{BOOTSTRAP_ADMIN_ID}'"
        )
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(chat_messages)").fetchall()}
    if "user_id" not in columns:
        conn.execute(
            f"ALTER TABLE chat_messages ADD COLUMN user_id TEXT NOT NULL DEFAULT '{BOOTSTRAP_ADMIN_ID}'"
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_chat_sessions_user_updated ON chat_sessions(user_id, updated_at)"
    )
    for name in ("model_profile_id", "model_profile_name", "model_name"):
        if name not in columns:
            conn.execute(f"ALTER TABLE chat_messages ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
    for name, definition in {"knowledge_scope_json": "TEXT NOT NULL DEFAULT '[]'", "pending_tool_json": "TEXT NOT NULL DEFAULT '{}'"}.items():
        if name not in session_columns:
            conn.execute(f"ALTER TABLE chat_sessions ADD COLUMN {name} {definition}")
    conn.execute("ALTER TABLE chat_messages ADD COLUMN trace_id TEXT NOT NULL DEFAULT ''")
    conn.execute("""CREATE TABLE IF NOT EXISTS chat_traces (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, session_id TEXT NOT NULL,
        summary_json TEXT NOT NULL, created_at TEXT NOT NULL
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_traces_user_created ON chat_traces(user_id, created_at)")

