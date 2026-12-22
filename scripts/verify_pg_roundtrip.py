"""Isolated SQLite → PostgreSQL → SQLite acceptance test using synthetic data."""
import os
from pathlib import Path
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from app import database as db
from app import task_queue as q
from app.pg_export import export
from app.pg_migration import migrate
from app.pg_runtime import connect
from app.shared_admission import initialize, ready
from app.auth import hash_password, authenticate_user
from tools.knowledge_base.service import create_knowledge_base


def main():
    if os.getenv("PLAN_TEST_ISOLATED") != "yes" or os.getenv("PLAN_BUSINESS_DB") not in {"plan_roundtrip", "plan_roundtrip_v2"}:
        raise RuntimeError("Fresh disposable plan_roundtrip database required")
    with tempfile.TemporaryDirectory() as root:
        os.environ["PLAN_DATABASE"] = "sqlite"
        db.DATA_DIR = Path(root)
        db.DB_PATH = Path(root) / "snapshot.db"
        db.UPLOAD_DIR = Path(root) / "uploads"
        db.init_db()
        with db.get_conn() as conn:
            conn.execute("INSERT INTO users(id,username,password_hash,role,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                         ("actor", "MixedCase", hash_password("virtual-only"), "user", db.now_iso(), db.now_iso()))
            conn.execute("INSERT INTO chat_request_usage VALUES (?,?,?)",
                         ("virtual-use","actor",datetime.now(timezone.utc).timestamp()))
            kb = create_knowledge_base(conn, "Virtual 001")
            conn.execute("INSERT INTO user_knowledge_base_access VALUES (?,?,?)", ("actor",kb["id"],db.now_iso()))
        migrate(db.DB_PATH)
        with connect() as pg:
            assert not pg.execute("SELECT 1 FROM pg_namespace WHERE nspname='plan_business'").fetchone()
        migrate(db.DB_PATH, apply=True)
        os.environ["PLAN_DATABASE"] = "postgres"
        db.init_db()
        with db.get_conn() as c:
            initialize(c)
            assert ready()
            assert authenticate_user(c, "mixedcase", "virtual-only")["id"] == "actor"
            version = c.execute("SELECT session_version FROM users WHERE id='actor'").fetchone()[0]
            c.execute("UPDATE users SET enabled=0 WHERE id='actor'")
            assert c.execute("SELECT session_version FROM users WHERE id='actor'").fetchone()[0] == version+1
            for i in range(12):
                q.enqueue_task(c, source="fixture", source_key=str(i), workflow_id="product-main-image", payload={})
        os.environ["TASK_QUEUE_TOTAL_CONCURRENCY"] = "2"

        def claim(_):
            with db.get_conn() as conn:
                return q.claim_next_task(conn, source="fixture")

        with ThreadPoolExecutor(max_workers=8) as pool:
            active = [task for task in pool.map(claim,range(8)) if task]
        assert len(active)==2 and len({task["id"] for task in active})==2
        with db.get_conn() as c:
            c.execute("UPDATE task_queue SET lease_expires_at='2000-01-01' WHERE status='running'")
            assert q.recover_expired_tasks(c)==2
            for task in active:
                try:
                    q.complete_task(c, task["id"], status="success", lease_owner=task["lease_owner"])
                except q.LeaseLostError:
                    continue
                raise AssertionError("stale owner accepted")
            c.execute("UPDATE task_queue SET status='skipped' WHERE status='pending'")
        with db.get_conn() as c:
            os.environ["TASK_QUEUE_TOTAL_CONCURRENCY"] = "1"
            for source, key in [("fast","fast-1"),("fast","fast-2"),("slow","slow-1")]:
                q.enqueue_task(c, source=source, source_key=key, workflow_id="product-main-image", payload={})
            first = q.claim_next_task(c, source="fast")
            assert first["source_key"] == "fast-1"
            assert not q.claim_next_task(c, source="slow")
            q.complete_task(c, first["id"], status="success", lease_owner=first["lease_owner"])
            assert not q.claim_next_task(c, source="fast")
            for source in ("slow","fast"):
                task = q.claim_next_task(c, source=source)
                assert task["source"] == source
                q.complete_task(c, task["id"], status="success", lease_owner=task["lease_owner"])
        copy = Path(root) / "rollback.db"
        export(db.DB_PATH, copy)
        with sqlite3.connect(copy) as c:
            assert c.execute("SELECT enabled FROM users WHERE id='actor'").fetchone()[0]==0
            assert c.execute("SELECT count(*) FROM task_queue WHERE status='failed'").fetchone()[0]==2
            assert not c.execute("PRAGMA foreign_key_check").fetchone()
        print("PASS snapshot, roles, session revocation, shared quota, parallel claims, stale leases, rollback")


if __name__ == "__main__":
    main()
