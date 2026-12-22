from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from ..catalog import JOB_KEYS, load, permitted
from ..database import get_conn, task_queue_dict
from ..task_queue import list_task_queue

router = APIRouter()


@router.get("/api/task-queue")
def get_task_queue(limit: int = 100) -> list[dict[str, Any]]:
    with get_conn() as conn:
        return list_task_queue(conn, limit)


@router.get("/api/task-queue/{task_id}")
def get_queue_task(task_id: str, request: Request) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM task_queue WHERE id=?", (task_id,)).fetchone()
        if row and request.state.user_role != "admin":
            team = request.state.department
            if (load(conn, "owner."+task_id, None) != [request.state.user_id, team]
                    or JOB_KEYS.get(row["workflow_id"]) not in permitted(conn, team)):
                raise HTTPException(403, "只能查看本人当前授权的任务")
        if row and request.state.user_role != "admin" and row["source"] != "admin":
            raise HTTPException(403, "无权查看此任务")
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
