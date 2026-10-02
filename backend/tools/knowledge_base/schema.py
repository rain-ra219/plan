from __future__ import annotations

from typing import Any


def ensure_schema(conn: Any) -> None:
    if "embedding_signature" in {row[1] for row in conn.execute("PRAGMA table_info(knowledge_documents)")}:
        return
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS knowledge_bases (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            vector_collection TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'ready',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS knowledge_documents (
            id TEXT PRIMARY KEY,
            knowledge_base_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            content_type TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            storage_path TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            chunk_count INTEGER NOT NULL DEFAULT 0,
            error_message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_knowledge_documents_base_status
        ON knowledge_documents(knowledge_base_id, status, created_at);

        CREATE TABLE IF NOT EXISTS knowledge_chunks (
            id TEXT PRIMARY KEY,
            knowledge_base_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            chunk_index INTEGER NOT NULL,
            page INTEGER NOT NULL DEFAULT 1,
            content TEXT NOT NULL,
            char_count INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE,
            FOREIGN KEY(document_id) REFERENCES knowledge_documents(id) ON DELETE CASCADE,
            UNIQUE(document_id, chunk_index)
        );

        CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_document
        ON knowledge_chunks(document_id, chunk_index);
        """
    )
    ensure_column(conn, "knowledge_documents", "chunk_strategy", "TEXT NOT NULL DEFAULT 'fixed_size'")
    ensure_column(conn, "knowledge_documents", "chunk_size", "INTEGER NOT NULL DEFAULT 800")
    ensure_column(conn, "knowledge_documents", "chunk_overlap", "INTEGER NOT NULL DEFAULT 120")
    ensure_column(conn, "knowledge_documents", "index_version", "INTEGER NOT NULL DEFAULT 1")
    # Version 0 is the legacy, unversioned Qdrant payload. It stays readable
    # until a successful reindex activates an explicitly versioned payload.
    ensure_column(conn, "knowledge_documents", "active_index_version", "INTEGER NOT NULL DEFAULT 0")
    ensure_column(conn, "knowledge_documents", "embedding_signature", "TEXT NOT NULL DEFAULT ''")
    ensure_column(conn, "knowledge_bases", "embedding_signature", "TEXT NOT NULL DEFAULT ''")


def ensure_column(conn: Any, table: str, column: str, definition: str) -> None:
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
