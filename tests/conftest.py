from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app import database as db  # noqa: E402


@pytest.fixture(scope="session")
def pg_test_store():
    if os.getenv("PLAN_TEST_PG") != "1":
        return None
    if os.getenv("PLAN_TEST_ISOLATED") != "yes" or os.getenv("PLAN_PG_HOST") not in {"admission-db", "127.0.0.1"}:
        raise RuntimeError("Use only the isolated test service")
    from app.pg_runtime import connect, install, TABLES
    from psycopg import sql
    previous = os.environ.get("PLAN_BUSINESS_DB")
    os.environ["PLAN_BUSINESS_DB"] = "plan_disposable_test"
    try:
        with connect() as pg, pg.transaction():
            if pg.execute("SELECT current_database()").fetchone()[0] != "plan_disposable_test":
                raise RuntimeError("Unexpected database")
            # Refuse to replace an existing schema, even in the test database.
            install(pg)
        return sql.SQL("TRUNCATE {} RESTART IDENTITY").format(
            sql.SQL(",").join(map(sql.Identifier, (*TABLES, "dispatch_turns", "dispatch_pollers"))))
    finally:
        if previous is None:
            os.environ.pop("PLAN_BUSINESS_DB", None)
        else:
            os.environ["PLAN_BUSINESS_DB"] = previous


@pytest.fixture(autouse=True)
def temp_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pg_test_store, request):
    for key in ("ADMIN_TOKEN", "APP_SESSION_SECRET", "APP_LOGIN_PASSWORD_HASH"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ALLOW_LOCAL_NO_AUTH", "true")
    data_dir = tmp_path / "data"
    storage_dir = tmp_path / "storage"

    monkeypatch.setattr(db, "DATA_DIR", data_dir)
    monkeypatch.setattr(db, "STORAGE_DIR", storage_dir)
    monkeypatch.setattr(db, "UPLOAD_DIR", storage_dir / "uploads")
    monkeypatch.setattr(db, "DB_PATH", data_dir / "platform.db")

    monkeypatch.setenv("PLAN_DATABASE", "sqlite")
    db.init_db()
    # These tests deliberately inspect SQLite pragmas or inject broken SQLite foreign keys.
    sqlite_only = (request.module.__name__.endswith("test_sqlite_runtime") or
                   request.node.name == "test_missing_linked_order_still_needs_review_in_overview")
    if pg_test_store is not None and not sqlite_only:
        from app.pg_runtime import connect, TABLES
        from app.pg_migration import identifiers
        from psycopg import sql
        monkeypatch.setenv("PLAN_BUSINESS_DB", "plan_disposable_test")
        with db.get_conn() as source, connect() as pg, pg.transaction():
            pg.execute(pg_test_store)
            for name in TABLES:
                cursor = source.execute(f'SELECT * FROM "{name}" ORDER BY rowid')
                records = cursor.fetchall()
                if not records:
                    continue
                columns = [desc[0] for desc in cursor.description]
                query = sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier(name), identifiers(columns))
                with pg.cursor().copy(query) as copy:
                    for row in records:
                        copy.write_row(tuple(row))
                for key in source.execute(f'PRAGMA table_info("{name}")'):
                    if key[5] and key[2] == "INTEGER":
                        pg.execute("SELECT setval(pg_get_serial_sequence(%s,%s), %s)",
                                   (name, key[1], max(row[key[1]] for row in records)))
        monkeypatch.setenv("PLAN_DATABASE", "postgres")
        db.init_db()
    return db
