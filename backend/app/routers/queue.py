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
            if load(conn, "owner." + task_id, None) != [
                request.state.user_id,
                team,
            ] or JOB_KEYS.get(row["workflow_id"]) not in permitted(conn, team):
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
        changed = conn.execute(
            "UPDATE task_queue SET status='skipped', error_message='管理员取消排队' WHERE id=? AND status='pending' AND source='admin'",
            (task_id,),
        ).rowcount
        if not changed:
            raise HTTPException(status_code=409, detail="仅可取消尚未执行的管理员任务")
    return {"status": "skipped"}


@router.post("/api/task-queue/{task_id}/control")
def control_task(task_id: str, request: Request, action: str):
    """Only intervene before the first attempt. Never replay unknown side effects."""
    import hashlib
    from .auth import require_admin_request
    from ..catalog import save, team_for
    from ..database import now_iso
    from ..workflow_registry import ensure_workflow_available, WorkflowRegistryError

    require_admin_request(request)
    changes = {
        "pause": ("pending", "paused"),
        "resume": ("paused", "pending"),
        "cancel": ("paused", "skipped"),
    }
    if action not in changes:
        raise HTTPException(422, "未知操作")
    before, after = changes[action]
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM task_queue WHERE id=? AND source='admin' AND attempt_count=0 AND status=?",
            (task_id, before),
        ).fetchone()
        if not row:
            raise HTTPException(409, "仅支持接管首次执行前的后台任务，请刷新状态")
        owner = load(conn, "owner." + task_id, None)
        key = "control." + task_id
        history = load(conn, key, [])
        fingerprint = hashlib.sha256(row["payload_json"].encode()).hexdigest()
        if action == "resume":
            if (
                not owner
                or not history
                or history[0].get("owner") != owner
                or history[0]["input"] != fingerprint
                or history[0]["workflow"] != row["workflow_id"]
            ):
                raise HTTPException(409, "缺少原始归属或任务已变更，请重新发起")
            uid, team = owner
            try:
                if team_for(conn, uid) != team or (
                    team
                    and JOB_KEYS.get(row["workflow_id"]) not in permitted(conn, team)
                ):
                    raise PermissionError
                if (
                    not team
                    and not conn.execute(
                        "SELECT 1 FROM users WHERE id=? AND role='admin' AND enabled=1",
                        (uid,),
                    ).fetchone()
                ):
                    raise PermissionError
                ensure_workflow_available(conn, row["workflow_id"])
            except (PermissionError, WorkflowRegistryError):
                raise HTTPException(403, "发起人或工作流当前无权执行") from None
        now = now_iso()
        changed = conn.execute(
            """UPDATE task_queue SET status=?,updated_at=?,ended_at=?,error_message=?
            WHERE id=? AND status=? AND attempt_count=0 AND source='admin' AND payload_json=?""",
            (
                after,
                now,
                now if action == "cancel" else None,
                "管理员取消" if action == "cancel" else None,
                task_id,
                before,
                row["payload_json"],
            ),
        ).rowcount
        if not changed:
            raise HTTPException(409, "任务状态已变化")
        event = dict(
            at=now,
            action=action,
            actor=request.state.user_id,
            owner=owner,
            input=fingerprint,
            workflow=row["workflow_id"],
        )
        save(conn, key, [event, *history][:50])
        return {"status": after}
