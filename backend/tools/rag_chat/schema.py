from __future__ import annotations

from typing import Any

from tools.knowledge_base.schema import ensure_schema as ensure_knowledge_schema


def ensure_schema(conn: Any) -> None:
    ensure_knowledge_schema(conn)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS chat_sessions (
            id TEXT PRIMARY KEY,
            knowledge_base_id TEXT NOT NULL,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS chat_messages (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            sources_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            FOREIGN KEY(session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_chat_messages_session_created
        ON chat_messages(session_id, created_at);
        """
    )
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(chat_messages)").fetchall()}
    for name in ("model_profile_id", "model_profile_name", "model_name"):
        if name not in columns:
            conn.execute(f"ALTER TABLE chat_messages ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")

