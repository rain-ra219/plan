from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import hmac
import os
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .database import get_conn, init_db
from .chat_limits import shared_enabled
from .catalog import actor, controlled
from .departments import allowed, router as department_router
from .auth import COOKIE_NAME, BOOTSTRAP_ADMIN_ID, ROLE_ADMIN, ROLE_USER, authentication_ready, get_session_user
from .routers.chat import router as chat_router
from .secretary import router as secretary_router
from . import secretary_runs, secretary_files, pilot, secretary_intake
from .work_items import cleaner, router as work_router
from .organization import router as organization_router
from .routers.auth import router as auth_router
from .routers.account import router as account_router
from .routers.agents import router as agent_router
from .routers.dashboard import router as dashboard_router
from .operations import record as record_operation
from time import monotonic
from .routers.logs import router as logs_router
from .routers.knowledge import router as knowledge_router
from .routers.mcp import router as mcp_router
from .routers.model_profiles import router as model_profiles_router
from .routers.modules import router as modules_router
from .routers.queue import router as queue_router
from .routers.workflows import router as workflows_router
from .routers.users import router as users_router
from .features import mount_features
from .tool_runtime import start_registered_tool_runtimes
from .manual_jobs import start_manual_workers


def cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "http://127.0.0.1:3000,http://localhost:3000")
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    return origins or ["http://127.0.0.1:3000", "http://localhost:3000"]


def admin_token() -> str:
    return os.getenv("ADMIN_TOKEN", "").strip()


def local_no_auth_enabled() -> bool:
    return os.getenv("ALLOW_LOCAL_NO_AUTH", "false").strip().lower() in {"1", "true", "yes"}


def request_admin_token(request: Request) -> str:
    header_token = request.headers.get("x-admin-token", "").strip()
    if header_token:
        return header_token
    authorization = request.headers.get("authorization", "").strip()
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return ""


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    if shared_enabled():
        from .shared_admission import initialize
        with get_conn() as conn:
            initialize(conn)
    record_operation("backend", "started")
    start_registered_tool_runtimes()
    start_manual_workers()
    wake = asyncio.Event()
    workers = [asyncio.create_task(secretary_runs.worker(wake)) for _ in range(2)]
    workers.append(asyncio.create_task(secretary_runs.reminder_loop()))
    cleanup = asyncio.create_task(cleaner())
    try:
        yield
    finally:
        for task in [cleanup, *workers]:
            task.cancel()
        await asyncio.gather(cleanup, *workers, return_exceptions=True)


app = FastAPI(title="AI 自动化控制台 Lite", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def admin_token_middleware(request: Request, call_next: Any) -> Any:
    expected = admin_token()
    public_api_paths = {"/api/health", "/api/auth/login"}
    optional_auth_paths = {"/api/auth/check"}
    protected_api = (
        request.method != "OPTIONS"
        and request.url.path.startswith("/api/")
        and request.url.path not in public_api_paths
    )
    if protected_api:
        provided = request_admin_token(request)
        with get_conn() as conn:
            auth_ready = authentication_ready(conn)
            identity = get_session_user(conn, request.cookies.get(COOKIE_NAME, ""))
        if expected and provided and hmac.compare_digest(provided, expected):
            request.state.user_id = BOOTSTRAP_ADMIN_ID
            request.state.user_role = ROLE_ADMIN
            request.state.username = "admin-token"
            request.state.avatar = ""
        elif identity:
            request.state.user_id = identity["id"]
            request.state.user_role = identity["role"]
            request.state.department = identity.get("department", "")
            request.state.username = identity["username"]
            request.state.avatar = identity.get("avatar", "")
        elif request.url.path in optional_auth_paths:
            return await call_next(request)
        elif not expected and not auth_ready and local_no_auth_enabled():
            request.state.user_id = BOOTSTRAP_ADMIN_ID
            request.state.user_role = ROLE_ADMIN
            request.state.username = "local"
            request.state.avatar = ""
        else:
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        if request.state.user_role == ROLE_USER and not allowed(request.state.department, request.method, request.url.path):
            return JSONResponse({"detail": "普通用户无权访问管理接口"}, status_code=403)
        if request.state.user_role == ROLE_USER:
            with get_conn() as conn:
                if not controlled(conn, request.state.department, request.url.path):
                    return JSONResponse({"detail":"部门未授权此功能"}, status_code=403)
    token = actor.set((request.state.user_id, getattr(request.state,"department","")) if protected_api else None)
    try:
        response = await call_next(request)
    finally:
        actor.reset(token)
    if protected_api:
        response.headers.setdefault("Cache-Control", "private, no-store")
    return response


@app.middleware("http")
async def operational_events(request: Request, call_next: Any) -> Any:
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    started = monotonic()
    component = "api"
    if request.url.path.startswith("/api/chat/"):
        component = "chat"
    elif request.url.path.startswith(("/api/knowledge-bases", "/api/knowledge-documents")):
        component = "knowledge"
    try:
        response = await call_next(request)
    except Exception:
        record_operation(component, 500, monotonic()-started)
        raise
    elapsed = monotonic()-started
    if response.status_code >= 500 or response.status_code == 429 or elapsed >= 10:
        record_operation(component, response.status_code, elapsed)
    return response


app.include_router(auth_router)
app.include_router(organization_router)
app.include_router(pilot.router)
app.include_router(work_router)
app.include_router(secretary_router)
app.include_router(secretary_runs.router)
app.include_router(secretary_intake.router)
app.include_router(secretary_files.router)
app.include_router(account_router)
app.include_router(agent_router)
app.include_router(department_router)
app.include_router(knowledge_router)
app.include_router(chat_router)
app.include_router(dashboard_router)
app.include_router(modules_router)
app.include_router(model_profiles_router)
app.include_router(mcp_router)
app.include_router(workflows_router)
app.include_router(logs_router)
app.include_router(queue_router)
app.include_router(users_router)
mount_features(app)


@app.get("/api/health")
def health() -> dict[str, str]:
    try:
        with get_conn() as conn:
            conn.execute("SELECT 1 FROM users LIMIT 1")
        if shared_enabled():
            from .shared_admission import ready
            if not ready():
                raise RuntimeError()
    except Exception:
        from fastapi import HTTPException
        raise HTTPException(503, "Service not ready") from None
    return {"status": "ok", **({"revision": os.environ["PLAN_REVISION"]} if len(os.getenv("PLAN_REVISION", "")) == 40 else {})}
