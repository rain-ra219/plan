from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

from app.database import get_conn, now_iso
from app.task_queue import LeaseLostError, claim_next_task, complete_task, retry_delay_seconds, retry_task, task_lease
from app.workflow_registry import run_workflow


logger = logging.getLogger(__name__)
_started = False
_lock = threading.Lock()


def start_knowledge_worker() -> None:
    global _started
    with _lock:
        if _started:
            return
        _started = True
        count = max(1, min(int(os.getenv("KNOWLEDGE_QUEUE_WORKERS", "1")), 3))
        for index in range(count):
            thread = threading.Thread(target=worker_loop, name=f"knowledge-worker-{index + 1}", daemon=True)
            thread.start()


def worker_loop() -> None:
    while True:
        processed = False
        try:
            processed = process_next_task()
        except Exception as exc:
            logger.error("knowledge queue worker failed (%s)", type(exc).__name__)
        time.sleep(1 if processed else 3)


def process_next_task() -> bool:
    with get_conn() as conn:
        task = claim_next_task(conn, source="knowledge")
        if not task:
            return False
        conn.commit()
        with task_lease(task):
            process_task(conn, task)
        return True


def process_task(conn: Any, task: dict[str, Any]) -> None:
    document_id = str((task.get("payload") or {}).get("document_id") or "")
    try:
        version = task.get("payload",{}).get("index_version")
        row = conn.execute("SELECT index_version FROM knowledge_documents WHERE id=?",(document_id,)).fetchone()
        if version is not None and (not row or row["index_version"] != version):
            raise ValueError("索引版本已失效")
        from .review import job_version
        token=job_version.set(version)
        try:
            output = run_workflow(conn, task["workflow_id"], document_id)
        finally:
            job_version.reset(token)
        complete_task(conn, task["id"], status="success", output=output, lease_owner=task["lease_owner"])
    except LeaseLostError:
        conn.rollback()
        raise
    except Exception as exc:
        from .service import document_failure
        _, error_message = document_failure(exc)
        if int(task.get("attempt_count") or 0) < int(task.get("max_attempts") or 1) and retryable(str(exc)):
            conn.execute(
                "UPDATE knowledge_documents SET status = 'queued', updated_at = ? WHERE id = ? AND index_version=COALESCE(?,index_version)",
                (now_iso(), document_id,version),
            )
            retry_task(
                conn,
                task["id"],
                lease_owner=task["lease_owner"],
                error_message=error_message,
                delay_seconds=retry_delay_seconds(int(task.get("attempt_count") or 1)),
            )
        else:
            complete_task(conn, task["id"], status="failed", error_message=error_message, lease_owner=task["lease_owner"])
    conn.commit()


def retryable(message: str) -> bool:
    text = message.lower()
    return any(
        marker in text
        for marker in ("429", "500", "502", "503", "504", "timeout", "network", "连接失败", "暂时")
    )

