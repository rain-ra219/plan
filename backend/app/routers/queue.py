from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ..database import get_conn, task_queue_dict
from ..task_queue import list_task_queue

router = APIRouter()


@router.get("/api/task-queue")
def get_task_queue(limit: int = 100) -> list[dict[str, Any]]:
    with get_conn() as conn:
        return list_task_queue(conn, limit)


@router.get("/api/task-queue/{task_id}")
def get_queue_task(task_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM task_queue WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="任务不存在")
        result = task_queue_dict(row)
        result.pop("payload", None)
        return result


@router.post("/api/task-queue/{task_id}/cancel")
def cancel_queue_task(task_id: str) -> dict[str, str]:
    with get_conn() as conn:
        changed = conn.execute("UPDATE task_queue SET status='skipped', error_message='管理员取消排队' WHERE id=? AND status='pending' AND source='admin'", (task_id,)).rowcount
        if not changed:
            raise HTTPException(status_code=409, detail="仅可取消尚未执行的管理员任务")
    return {"status": "skipped"}
