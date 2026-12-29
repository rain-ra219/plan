"""Durable execution for admin-triggered long workflows."""
from __future__ import annotations

import logging
import threading
import time
import uuid

from .database import get_conn
from .task_queue import LeaseLostError, claim_next_task, complete_task, enqueue_task, queue_worker_count, task_lease
from .workflow_registry import call_tool_entrypoint, ensure_workflow_available, run_workflow

_started = False
_lock = threading.Lock()


def submit_job(conn, workflow_id: str, args: list, kwargs: dict, *, product_task_id: str = "") -> dict:
    ensure_workflow_available(conn, workflow_id)
    job = enqueue_task(conn, source="admin", source_key=f"admin:{uuid.uuid4().hex}", workflow_id=workflow_id,
                       payload={"args": args, "kwargs": kwargs, "product_task_id": product_task_id}, max_attempts=1)
    return {"job_id": job["id"], "status": "pending", "poll_url": f"/api/task-queue/{job['id']}"}


def process_next_job() -> bool:
    with get_conn() as conn:
        task = claim_next_task(conn, source="admin")
        if not task:
            return False
        conn.commit()
        with task_lease(task):
            try:
                payload = task["payload"]
                if payload.get("product_task_id"):
                    from .agent_actions import check_image_job
                    check_image_job(conn, task["id"])
                result = run_workflow(conn, task["workflow_id"], *payload["args"], **payload["kwargs"])
                status = result.get("status", "success") if isinstance(result, dict) else "success"
                status = status if status in {"success", "partial_success", "failed", "skipped"} else "success"
                if payload.get("product_task_id"):
                    task_view = call_tool_entrypoint(
                        "product-main-image", "getTask", conn, payload["product_task_id"], include_source_images=False
                    )
                    result = {"task": task_view, "workflow": result}
                complete_task(conn, task["id"], status=status, output=result, lease_owner=task["lease_owner"],
                              error_message=str(result.get("error", "")) if isinstance(result, dict) else "")
            except LeaseLostError:
                conn.rollback()
                raise
            except Exception as exc:
                conn.rollback()
                complete_task(conn, task["id"], status="failed", error_message=str(exc)[:1000], lease_owner=task["lease_owner"])
        return True


def start_manual_workers() -> None:
    global _started
    with _lock:
        if _started:
            return
        _started = True

    def loop():
        while True:
            try:
                processed = process_next_job()
            except Exception:
                logging.getLogger(__name__).exception("Admin workflow worker failed")
                processed = False
            time.sleep(1 if processed else 3)

    for index in range(queue_worker_count()):
        threading.Thread(target=loop, name=f"admin-worker-{index}", daemon=True).start()
