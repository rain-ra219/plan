from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from ..auth import ROLE_ADMIN
from ..operations import overview

from ..database import get_conn, row_to_dict

router = APIRouter()


@router.get("/api/task-logs")
def list_task_logs(limit: int = 100) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM task_logs ORDER BY started_at DESC LIMIT ?",
            (min(max(limit, 1), 500),),
        ).fetchall()
        return [row_to_dict(row) for row in rows]


@router.get("/api/operations")
def operations_status(request: Request):
    if request.state.user_role != ROLE_ADMIN:
        raise HTTPException(403, "仅管理员可以查看运行状态")
    return overview()
