import sqlite3

import pytest


def test_session_lifecycle(temp_db):
    with temp_db.get_conn() as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 30000
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        conn.execute("INSERT INTO login_attempts VALUES ('existing', 1)")
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
    with pytest.raises(ValueError), temp_db.get_conn() as conn:
        conn.execute("DELETE FROM login_attempts")
        raise ValueError("rollback")
    temp_db.init_db()
    with temp_db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM login_attempts WHERE scope='existing'").fetchone()[0] == 1
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize("query, expected", [
    ("DELETE FROM login_attempts WHERE created_at < ?", "idx_login_expiry"),
    ("DELETE FROM chat_request_usage WHERE created_at < ?", "idx_chat_usage_expiry"),
    ("DELETE FROM chat_request_slots WHERE expires_at <= ?", "idx_chat_slot_expiry"),
    ("SELECT count(*) FROM chat_request_slots WHERE user_id = ?", "idx_chat_slot_owner"),
])
def test_expiry_and_slot_indexes(temp_db, query, expected):
    with temp_db.get_conn() as conn:
        plan = conn.execute("EXPLAIN QUERY PLAN " + query, (100,)).fetchall()
        assert any(expected in row["detail"] and "SEARCH" in row["detail"] for row in plan)
