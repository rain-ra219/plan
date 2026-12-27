from __future__ import annotations

import os
import logging
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import Any

from .database import BEIJING_TZ, from_json, get_conn, now_iso, task_queue_dict, to_json


PENDING = "pending"
RUNNING = "running"
SUCCESS = "success"
PARTIAL_SUCCESS = "partial_success"
FAILED = "failed"
SKIPPED = "skipped"
TERMINAL_STATUSES = {SUCCESS, PARTIAL_SUCCESS, FAILED, SKIPPED}
DEFAULT_TOTAL_CONCURRENCY = 5
DEFAULT_GROUP_LIMITS = {
    "image": 3,
    "csv": 2,
    "xhs": 2,
    "knowledge": 1,
}
DEFAULT_WORKFLOW_GROUPS = {
    "product-main-image": "image",
    "product-main-detail": "image",
    "lead-import-to-feishu": "csv",
    "xhs-link-analysis": "xhs",
    "xhs-weekly-report": "xhs",
    "knowledge-document-ingest": "knowledge",
}
_current_lease: ContextVar[tuple[str, str] | None] = ContextVar("queue_lease", default=None)


class LeaseLostError(RuntimeError):
    pass


def lease_seconds() -> int:
    return env_int("TASK_QUEUE_LEASE_SECONDS", 600, minimum=30, maximum=7200)


def recover_expired_tasks(conn: Any) -> int:
    current = now_iso()
    legacy_cutoff = (datetime.now(BEIJING_TZ) - timedelta(seconds=lease_seconds())).isoformat(timespec="seconds")
    lock = " FOR UPDATE SKIP LOCKED" if getattr(conn, "postgres", False) else ""
    rows = conn.execute("""
        SELECT * FROM task_queue WHERE status = 'running' AND
        ((lease_expires_at IS NOT NULL AND lease_expires_at <= ?) OR
         (lease_expires_at IS NULL AND (locked_at IS NULL OR locked_at <= ?)))
    """ + lock, (current, legacy_cutoff)).fetchall()
    for row in rows:
        # Replaying an interrupted external write/generation may duplicate a
        # charge or business record. Only idempotent indexing is auto-replayed.
        retry = row["source"] == "knowledge" and row["attempt_count"] < row["max_attempts"]
        status = PENDING if retry else FAILED
        message = "执行租约过期，重新排队" if retry else "执行租约过期；外部执行结果需人工核对后再重试"
        conn.execute("""
            UPDATE task_queue SET status=?, lease_owner=NULL, lease_expires_at=NULL,
                locked_at=NULL, run_after=NULL, updated_at=?, error_message=?, ended_at=?
            WHERE id=? AND status='running'
        """, (status, current, message, None if retry else current, row["id"]))
        if row['workflow_run_id']:
            conn.execute("""UPDATE workflow_runs SET status='failed',ended_at=?,error_message=?
                WHERE id=? AND status='running'""", (current, message, row['workflow_run_id']))
        if row["source"] == "knowledge":
            document_id = from_json(row["payload_json"], {}).get("document_id", "")
            conn.execute("""UPDATE knowledge_documents SET status = CASE
                WHEN ? = 1 THEN 'queued' WHEN chunk_count > 0 THEN 'ready' ELSE 'failed' END,
                error_message=?, updated_at=? WHERE id=? AND index_version=COALESCE(?,index_version)""",
                (int(retry), message, current, document_id,from_json(row["payload_json"], {}).get("index_version")))
    return len(rows)


def heartbeat_task(conn: Any, task_id: str, owner: str) -> bool:
    return conn.execute("""UPDATE task_queue SET locked_at=?, lease_expires_at=?
        WHERE id=? AND lease_owner=? AND status='running' AND lease_expires_at > ?""",
        (now_iso(), retry_after(lease_seconds()), task_id, owner, now_iso())).rowcount == 1


def assert_current_lease(conn: Any) -> None:
    lease = _current_lease.get()
    lock = " FOR UPDATE" if getattr(conn, "postgres", False) and conn.in_transaction else ""
    if lease and not conn.execute("""SELECT 1 FROM task_queue
        WHERE id=? AND lease_owner=? AND status='running' AND lease_expires_at > ?""" + lock,
        (*lease, now_iso())).fetchone():
        raise LeaseLostError("任务租约已失效，拒绝提交旧 worker 的结果")


def bind_current_workflow_run(conn: Any, run_id: str) -> None:
    """Bind before external work so interrupted runs can be reconciled with the queue."""
    lease = _current_lease.get()
    if lease:
        assert_task_owner(conn, *lease)
        conn.execute('UPDATE task_queue SET workflow_run_id=? WHERE id=?', (run_id, lease[0]))


@contextmanager
def task_lease(task: dict[str, Any]):
    stop = threading.Event()
    owner = str(task["lease_owner"])
    token = _current_lease.set((task["id"], owner))

    def renew():
        while not stop.wait(min(30, lease_seconds() / 3)):
            try:
                with get_conn() as heartbeat_conn:
                    if not heartbeat_task(heartbeat_conn, task["id"], owner):
                        return
            except Exception:
                logging.getLogger(__name__).exception("Queue heartbeat failed for %s", task["id"])

    thread = threading.Thread(target=renew, name=f"lease-{task['id']}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1)
        _current_lease.reset(token)


def enqueue_task(
    conn: Any,
    *,
    source: str,
    source_key: str,
    workflow_id: str,
    payload: dict[str, Any],
    listener_id: str = "",
    intake_run_id: str = "",
    remote_record_id: str = "",
    priority: int = 100,
    max_attempts: int = 1,
) -> dict[str, Any]:
    current = now_iso()
    task_id = f"queue_{uuid.uuid4().hex[:12]}"
    cursor = conn.execute(
        """
        INSERT OR IGNORE INTO task_queue (
            id, source, source_key, workflow_id, listener_id, intake_run_id,
            remote_record_id, payload_json, status, priority, max_attempts,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)
        """,
        (
            task_id,
            source,
            source_key,
            workflow_id,
            listener_id or None,
            intake_run_id or None,
            remote_record_id or None,
            to_json(payload),
            priority,
            max(1, int(max_attempts)),
            current,
            current,
        ),
    )
    row = conn.execute("SELECT * FROM task_queue WHERE source_key = ?", (source_key,)).fetchone()
    result = task_queue_dict(row)
    result["created"] = cursor.rowcount == 1
    from .catalog import actor, save
    identity = actor.get()
    if identity and result["created"]:
        save(conn, "owner."+task_id, list(identity))
    return result


def claim_next_task(conn: Any, *, source: str = "", ready_at: str | None = None) -> dict[str, Any] | None:
    postgres = getattr(conn, "postgres", False)
    if postgres:
        if not conn.in_transaction:
            conn.execute("BEGIN")
        # The short admission transaction covers all workers and source-specific pollers.
        conn.execute("SELECT pg_advisory_xact_lock(4930023)")
    elif not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    recover_expired_tasks(conn)
    current = now_iso()
    params: list[Any] = [current, current, current, uuid.uuid4().hex, retry_after(lease_seconds())]
    total_limit = queue_total_concurrency()
    group_limits = queue_group_limits()
    workflow_groups = queue_workflow_groups()

    source_filter = ""
    if source:
        source_filter = "AND q.source = ?"

    params.append(ready_at or current)
    if source:
        params.append(source)

    params.extend(group_limit_params(group_limits, workflow_groups))
    params.append(total_limit)
    claim_filter = ""
    if postgres and source:
        # A busy source must yield to a waiting peer, but never claim its jobs.
        # Pollers sleeping/crashing for more than two poll intervals lose their turn.
        conn.execute("""INSERT INTO dispatch_pollers(source,waiting_until)
            VALUES (?,clock_timestamp()+interval '7 seconds')
            ON CONFLICT(source) DO UPDATE SET waiting_until=excluded.waiting_until""", (source,))
        source_filter = """AND (q.source=? OR EXISTS (
            SELECT 1 FROM dispatch_pollers p WHERE p.source=q.source
            AND p.waiting_until > statement_timestamp()))"""
        claim_filter = "AND source=?"
        params.append(source)
    fairness = ""
    ordering = "q.priority ASC, q.created_at ASC"
    lock = ""
    if postgres:
        fairness = """LEFT JOIN dispatch_turns t ON t.source=q.source
            AND t.lane=coalesce(nullif(q.listener_id,''),q.workflow_id)"""
        ordering = "q.priority, coalesce(t.turn,0), q.created_at, q._plan_order"
        lock = "FOR UPDATE OF q SKIP LOCKED"

    row = conn.execute(
        f"""
        UPDATE task_queue
        SET status = 'running',
            attempt_count = attempt_count + 1,
            locked_at = ?,
            started_at = COALESCE(started_at, ?),
            updated_at = ?, lease_owner = ?, lease_expires_at = ?
        WHERE id = (
            SELECT q.id
            FROM task_queue q
            {fairness}
            WHERE q.status = 'pending'
              AND (q.run_after IS NULL OR q.run_after <= ?)
              {source_filter}
              AND {group_limit_sql(group_limits, workflow_groups)}
              AND (
                  SELECT COUNT(*)
                  FROM task_queue r
                  WHERE r.status = 'running'
              ) < ?
            ORDER BY {ordering}
            LIMIT 1 {lock}
        ) {claim_filter}
        RETURNING *
        """,
        params,
    ).fetchone()
    if postgres and row:
        conn.execute("DELETE FROM dispatch_pollers WHERE source=?", (row["source"],))
        conn.execute("""INSERT INTO dispatch_turns(source,lane,turn)
            VALUES (?,?,nextval('dispatch_seq'))
            ON CONFLICT(source,lane) DO UPDATE SET turn=excluded.turn""",
            (row["source"], row["listener_id"] or row["workflow_id"]))
    return task_queue_dict(row) if row else None


def complete_task(
    conn: Any,
    task_id: str,
    *,
    status: str,
    output: dict[str, Any] | None = None,
    workflow_run_id: str = "",
    error_message: str = "",
    lease_owner: str = "",
) -> dict[str, Any]:
    assert_task_owner(conn, task_id, lease_owner)
    if status not in TERMINAL_STATUSES:
        raise ValueError(f"invalid queue task status: {status}")
    current = now_iso()
    conn.execute(
        """
        UPDATE task_queue
        SET status = ?,
            output_summary = ?,
            workflow_run_id = COALESCE(?, workflow_run_id),
            error_message = ?,
            ended_at = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (
            status,
            to_json(output or {}),
            workflow_run_id or None,
            error_message or None,
            current,
            current,
            task_id,
        ),
    )
    row = conn.execute("SELECT * FROM task_queue WHERE id = ?", (task_id,)).fetchone()
    if row['workflow_run_id']:
        conn.execute("""UPDATE workflow_runs SET status=?,ended_at=?,error_message=?
            WHERE id=? AND status='running'""", (status, current, error_message, row['workflow_run_id']))
    return task_queue_dict(row)


def retry_task(
    conn: Any,
    task_id: str,
    *,
    error_message: str,
    delay_seconds: int,
    output: dict[str, Any] | None = None,
    lease_owner: str = "",
) -> dict[str, Any]:
    assert_task_owner(conn, task_id, lease_owner)
    current = now_iso()
    conn.execute(
        """
        UPDATE task_queue
        SET status = 'pending',
            output_summary = ?,
            error_message = ?,
            run_after = ?,
            locked_at = NULL,
            lease_owner = NULL, lease_expires_at = NULL,
            updated_at = ?
        WHERE id = ?
        """,
        (
            to_json(output or {}),
            error_message or None,
            retry_after(delay_seconds),
            current,
            task_id,
        ),
    )
    row = conn.execute("SELECT * FROM task_queue WHERE id = ?", (task_id,)).fetchone()
    return task_queue_dict(row)


def assert_task_owner(conn: Any, task_id: str, owner: str) -> None:
    # BEGIN IMMEDIATE fences the check and update in the same transaction.
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    lock = " FOR UPDATE" if getattr(conn, "postgres", False) else ""
    if owner and not conn.execute("""SELECT 1 FROM task_queue
        WHERE id=? AND lease_owner=? AND status='running' AND lease_expires_at > ?""" + lock,
        (task_id, owner, now_iso())).fetchone():
        raise LeaseLostError("任务租约已被收回")


def list_task_queue(conn: Any, limit: int = 100) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT *
        FROM task_queue
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (min(max(limit, 1), 300),),
    ).fetchall()
    return [task_queue_dict(row) for row in rows]


def queue_total_concurrency() -> int:
    return env_int("TASK_QUEUE_TOTAL_CONCURRENCY", DEFAULT_TOTAL_CONCURRENCY, minimum=1, maximum=20)


def queue_group_limits() -> dict[str, int]:
    return {
        "image": env_int("TASK_QUEUE_IMAGE_CONCURRENCY", DEFAULT_GROUP_LIMITS["image"], minimum=1, maximum=20),
        "csv": env_int("TASK_QUEUE_CSV_CONCURRENCY", DEFAULT_GROUP_LIMITS["csv"], minimum=1, maximum=20),
        "xhs": env_int("TASK_QUEUE_XHS_CONCURRENCY", DEFAULT_GROUP_LIMITS["xhs"], minimum=1, maximum=20),
        "knowledge": env_int("TASK_QUEUE_KNOWLEDGE_CONCURRENCY", DEFAULT_GROUP_LIMITS["knowledge"], minimum=1, maximum=3),
    }


def queue_workflow_groups() -> dict[str, str]:
    return DEFAULT_WORKFLOW_GROUPS.copy()


def queue_worker_count() -> int:
    return env_int("TASK_QUEUE_WORKERS", queue_total_concurrency(), minimum=1, maximum=20)


def retry_after(delay_seconds: int) -> str:
    return (datetime.now(BEIJING_TZ) + timedelta(seconds=max(delay_seconds, 1))).isoformat(timespec="seconds")


def retry_delay_seconds(attempt_count: int) -> int:
    return min(300, 30 * (2 ** max(attempt_count - 1, 0)))


def group_limit_sql(group_limits: dict[str, int], workflow_groups: dict[str, str], *, source: str = "") -> str:
    grouped = workflows_by_group(group_limits, workflow_groups)
    clauses: list[str] = []
    for group, workflows in grouped.items():
        placeholders = ", ".join("?" for _ in workflows)
        source_filter = "AND r.source = ?" if source else ""
        clauses.append(
            f"""
            (
                q.workflow_id IN ({placeholders})
                AND (
                    SELECT COUNT(*)
                    FROM task_queue r
                    WHERE r.status = 'running'
                      AND r.workflow_id IN ({placeholders})
                      {source_filter}
                ) < ?
            )
            """
        )
    if not clauses:
        return "1 = 1"
    all_workflows = [workflow for workflows in grouped.values() for workflow in workflows]
    other_placeholders = ", ".join("?" for _ in all_workflows)
    clauses.append(f"q.workflow_id NOT IN ({other_placeholders})")
    return "(" + " OR ".join(clauses) + ")"


def group_limit_params(group_limits: dict[str, int], workflow_groups: dict[str, str], *, source: str = "") -> list[Any]:
    grouped = workflows_by_group(group_limits, workflow_groups)
    params: list[Any] = []
    all_workflows: list[str] = []
    for group, workflows in grouped.items():
        params.extend(workflows)
        params.extend(workflows)
        if source:
            params.append(source)
        params.append(group_limits[group])
        all_workflows.extend(workflows)
    params.extend(all_workflows)
    return params


def workflows_by_group(group_limits: dict[str, int], workflow_groups: dict[str, str]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for workflow_id, group in workflow_groups.items():
        if group not in group_limits:
            continue
        grouped.setdefault(group, []).append(workflow_id)
    return grouped


def env_int(name: str, default: int, *, minimum: int, maximum: int) -> int:
    try:
        return max(minimum, min(int(os.getenv(name, str(default))), maximum))
    except ValueError:
        return default
