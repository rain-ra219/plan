from __future__ import annotations

from app.demo_data import clear_demo_data, seed_demo_data


def test_demo_seed_is_idempotent_and_populates_interview_views(temp_db):
    with temp_db.get_conn() as conn:
        first = seed_demo_data(conn)
        second = seed_demo_data(conn)

        assert first == second
        assert second == {
            "knowledge_bases": 3,
            "users": 2,
            "chat_sessions": 2,
            "workflow_runs": 7,
            "task_queue": 7,
            "leads": 6,
            "customers": 4,
            "product_tasks": 3,
        }
        today = temp_db.now_iso()[:10]
        dashboard_runs = conn.execute(
            "SELECT COUNT(*) FROM workflow_runs WHERE id LIKE 'demo_%' AND started_at LIKE ?",
            (f"{today}%",),
        ).fetchone()[0]
        assert dashboard_runs == 7
        assert conn.execute("SELECT COUNT(*) FROM task_logs WHERE task_id LIKE 'demo_%'").fetchone()[0] == 7


def test_demo_clear_preserves_non_demo_rows(temp_db):
    with temp_db.get_conn() as conn:
        seed_demo_data(conn)
        conn.execute(
            """
            INSERT INTO customers (id, customer_name, lead_count, pending_count, created_at, updated_at)
            VALUES ('real_customer', '真实客户', 0, 0, ?, ?)
            """,
            (temp_db.now_iso(), temp_db.now_iso()),
        )
        result = clear_demo_data(conn)

        assert all(count == 0 for count in result.values())
        assert conn.execute("SELECT customer_name FROM customers WHERE id = 'real_customer'").fetchone()[0] == "真实客户"
