"""Server-side department policy. The role and department always come from the current user row."""
from pathlib import Path
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

Department = Literal["", "commerce", "finance", "hr"]
router = APIRouter()
COLUMN = "TEXT NOT NULL DEFAULT '' CHECK (department IN ('','commerce','finance','hr'))"


def ensure_department(conn):
    columns = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    if "tool_usage_json" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN tool_usage_json TEXT NOT NULL DEFAULT '{}'")
    if "department" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN department " + COLUMN)


def allowed(department: str, method: str, path: str) -> bool:
    path = path.rstrip("/")
    if path.startswith("/api/auth/"):
        return True
    if path == "/api/finance/workspace":
        return department == "finance" and method == "GET"
    if path == "/api/admin/users":
        return department == "hr" and method in {"GET", "POST"}
    if re.fullmatch(r"/api/admin/users/[^/]+", path):
        return department == "hr" and method in {"PUT", "DELETE"}
    if path.startswith("/api/chat/"):
        if path.startswith("/api/chat/trade-inbox"):
            return department == "commerce"
        return path != "/api/chat/models"
    if department != "commerce":
        return False
    if path in {"/api/leads", "/api/customers", "/api/xhs/prompts"}:
        return method == "GET"
    if path in {"/api/xhs-weekly-report/run", "/api/workflows/lead-import/run"}:
        return method == "POST"
    if path == "/api/commerce/operations/mcp":
        return False
    if path.startswith("/api/commerce/shops") and not path.endswith(("/sync", "/inventory")):
        return False
    if re.fullmatch(r"/api/task-queue/[^/]+", path):
        return method == "GET"
    from .catalog import key_for_path, REGISTRY
    key = key_for_path(path)
    return bool(key and REGISTRY[key].team == "commerce" and key not in {"xhsReport","upload"})


@router.get("/api/finance/workspace", response_class=HTMLResponse)
def finance_workspace(request: Request):
    if request.state.user_role != "admin" and getattr(request.state, "department", "") != "finance":
        raise HTTPException(403, "仅财务部和管理员可以使用")
    return HTMLResponse(Path(__file__).with_name("finance.html").read_text("utf8"), headers={
        "Cache-Control": "private, no-store",
        "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                   "connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'",
        "Referrer-Policy": "no-referrer",
    })
