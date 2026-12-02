"""Versioned report imports and human-owned operational tasks."""


def ensure_schema(conn):
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS commerce_sources (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, platform TEXT NOT NULL,
            data_mode TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL, currency TEXT NOT NULL DEFAULT 'CNY'
        );
        CREATE TABLE IF NOT EXISTS commerce_imports (
            id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES commerce_sources(id),
            kind TEXT NOT NULL, filename TEXT NOT NULL, status TEXT NOT NULL,
            row_count INTEGER NOT NULL, payload_json TEXT NOT NULL, metadata_json TEXT NOT NULL,
            created_by TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
            committed_at TEXT, commit_seq INTEGER, reverted_at TEXT, reverted_by TEXT
        );
        CREATE TABLE IF NOT EXISTS commerce_import_records (
            batch_id TEXT NOT NULL REFERENCES commerce_imports(id), record_key TEXT NOT NULL,
            data_json TEXT NOT NULL, PRIMARY KEY(batch_id,record_key)
        );
        CREATE INDEX IF NOT EXISTS commerce_import_source ON commerce_imports(source_id,kind,status,commit_seq);
        CREATE TABLE IF NOT EXISTS commerce_todos (
            id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES commerce_sources(id),
            rule_key TEXT NOT NULL, title TEXT NOT NULL, severity TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open', condition_active INTEGER NOT NULL DEFAULT 1,
            assignee TEXT NOT NULL DEFAULT '', due_date TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
            evidence_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(source_id,rule_key)
        );
        CREATE TABLE IF NOT EXISTS commerce_todo_events (
            id INTEGER PRIMARY KEY, todo_id TEXT NOT NULL REFERENCES commerce_todos(id),
            actor TEXT NOT NULL, action TEXT NOT NULL, detail_json TEXT NOT NULL, created_at TEXT NOT NULL
        );
    ''')
    columns = {row[1] for row in conn.execute('PRAGMA table_info(commerce_imports)')}
    if 'reverted_by' not in columns:
        conn.execute('ALTER TABLE commerce_imports ADD COLUMN reverted_by TEXT')
    if 'currency' not in {row[1] for row in conn.execute('PRAGMA table_info(commerce_sources)')}:
        conn.execute("ALTER TABLE commerce_sources ADD COLUMN currency TEXT NOT NULL DEFAULT 'CNY'")
