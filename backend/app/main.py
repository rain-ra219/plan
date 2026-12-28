from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import hmac
import threading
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
from .routers.auth import router as auth_router
from .routers.account import router as account_router
from .routers.agents import router as agent_router
from .routers.dashboard import router as dashboard_router
from .routers.data import router as data_router
from .routers.feishu import router as feishu_router
from .routers.intake import router as intake_router
from .operations import record as record_operation
from time import monotonic
from .product_archive import router as archive_router
from .routers.logs import router as logs_router
from .routers.knowledge import router as knowledge_router
from .routers.mcp import router as mcp_router
from .routers.model_profiles import router as model_profiles_router
from .routers.modules import router as modules_router
from .routers.product import router as product_router
from .routers.commerce import router as commerce_router
from .routers.commerce_operations import router as commerce_operations_router
from .routers.migration import router as migration_router
from .routers.customer_service import router as customer_service_router
from .routers.trade_inbox import router as trade_inbox_router
from .routers.inquiry import router as inquiry_router, BUYER_PATHS
from tools.customer_service.inquiry import run_worker
from .routers.personal_shop import router as personal_shop_router
from .routers.personal_shop_assets import router as personal_shop_assets_router
from .routers.acquisition import router as acquisition_router
from .routers.queue import router as queue_router
from .routers.workflows import router as workflows_router
from .routers.xhs import router as xhs_router
from .routers.users import router as users_router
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
    stop = threading.Event()
    worker = threading.Thread(target=run_worker, args=(stop,), name='inquiry-worker', daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=1)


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
    public_api_paths = {"/api/health", "/api/auth/login", *BUYER_PATHS}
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
app.include_router(account_router)
app.include_router(agent_router)
app.include_router(department_router)
app.include_router(knowledge_router)
app.include_router(chat_router)
app.include_router(dashboard_router)
app.include_router(modules_router)
app.include_router(model_profiles_router)
app.include_router(feishu_router)
app.include_router(mcp_router)
app.include_router(product_router)
app.include_router(commerce_router)
app.include_router(commerce_operations_router)
app.include_router(customer_service_router)
app.include_router(trade_inbox_router)
app.include_router(inquiry_router)
app.include_router(migration_router)
app.include_router(personal_shop_router)
app.include_router(personal_shop_assets_router)
app.include_router(acquisition_router)
app.include_router(intake_router)
app.include_router(workflows_router)
app.include_router(logs_router)
app.include_router(archive_router)
app.include_router(queue_router)
app.include_router(data_router)
app.include_router(xhs_router)
app.include_router(users_router)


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
    return {"status": "ok"}
