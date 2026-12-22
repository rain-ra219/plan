from __future__ import annotations

from urllib.parse import quote
import hashlib
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from ..auth import (
    COOKIE_NAME,
    CONFIG_ACCESS_COOKIE_NAME,
    CONFIG_ACCESS_TTL_SECONDS,
    ROLE_ADMIN,
    SESSION_TTL_SECONDS,
    authenticate_user,
    authentication_ready,
    cookie_secure,
    config_password_hash,
    create_config_access_token,
    create_session_token,
    hash_password,
    set_config_password,
    verify_config_access_token,
    verify_password,
)
from ..database import get_conn, now_iso


router = APIRouter()


class LoginPayload(BaseModel):
    username: str = ""
    password: str = ""
    next: str = "/chat"


class PasswordPayload(BaseModel):
    currentPassword: str = ""
    newPassword: str = ""


class ConfigPasswordPayload(BaseModel):
    password: str = ""


@router.get("/auth/login")
def legacy_login_redirect() -> RedirectResponse:
    return RedirectResponse("/login", status_code=302)


@router.post("/api/auth/login")
def login(payload: LoginPayload, request: Request) -> JSONResponse:
    with get_conn() as conn:
        check_login_rate(conn, request.client.host if request.client else "unknown", payload.username)
        if not authentication_ready(conn):
            raise HTTPException(status_code=503, detail="管理员账号尚未初始化")
        identity = authenticate_user(conn, payload.username, payload.password)
    if not identity:
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    next_path = safe_next_path(payload.next)
    if identity["role"] != ROLE_ADMIN and identity.get("department"):
        if next_path != "/admin?view=account":
            next_path = "/admin" if next_path != "/trade-inbox" or identity["department"] != "commerce" else next_path
    elif identity["role"] != ROLE_ADMIN and next_path.startswith("/admin"):
        next_path = "/chat"
    response = JSONResponse({"ok": True, "next": next_path, "user": identity})
    response.set_cookie(
        COOKIE_NAME,
        create_session_token(identity["id"], identity["username"], identity["role"], session_version=identity["sessionVersion"]),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=cookie_secure(),
        samesite="lax",
        path="/",
    )
    return response


def check_login_rate(conn, client_ip: str, username: str) -> None:
    current = time.time()
    scopes = [(f"ip:{client_ip}", 100), (f"account:{client_ip}:{username.strip().lower()}", 10)]
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("DELETE FROM login_attempts WHERE created_at < ?", (current - 600,))
    for raw, limit in scopes:
        scope = hashlib.sha256(raw.encode()).hexdigest()
        count = conn.execute("SELECT COUNT(*) FROM login_attempts WHERE scope=?", (scope,)).fetchone()[0]
        if count >= limit:
            conn.commit()
            raise HTTPException(status_code=429, detail="登录尝试过于频繁，请 10 分钟后重试", headers={"Retry-After": "600"})
        conn.execute("INSERT INTO login_attempts VALUES (?, ?)", (scope, current))
    conn.commit()


@router.get("/api/auth/check")
def check_session(request: Request) -> Response:
    if getattr(request.state, "user_id", ""):
        return Response(status_code=204)
    requested_path = request.headers.get("x-forwarded-uri", "/chat")
    next_path = safe_next_path(requested_path)
    return RedirectResponse(f"/login?next={quote(next_path, safe='')}", status_code=302)


@router.get("/api/auth/me")
def current_user(request: Request) -> dict[str, str | bool]:
    user_id = getattr(request.state, "user_id", "")
    role = getattr(request.state, "user_role", "")
    username = getattr(request.state, "username", "")
    avatar = getattr(request.state, "avatar", "")
    if user_id and role:
        return {
            "authenticated": True,
            "department": getattr(request.state, "department", ""),
            "id": user_id,
            "username": username,
            "role": role,
            "avatar": avatar,
        }
    raise HTTPException(status_code=401, detail="Unauthorized")


@router.put("/api/auth/password")
def change_password(payload: PasswordPayload, request: Request) -> dict[str, bool]:
    user_id = getattr(request.state, "user_id", "")
    if not user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")
    if len(payload.newPassword.strip()) < 8:
        raise HTTPException(status_code=400, detail="新密码至少需要 8 个字符")
    with get_conn() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row or not verify_password(payload.currentPassword, row["password_hash"]):
            raise HTTPException(status_code=400, detail="当前密码错误")
        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (hash_password(payload.newPassword.strip()), now_iso(), user_id),
        )
    return {"ok": True}


@router.get("/api/auth/config-access")
def config_access_status(request: Request) -> dict[str, bool]:
    require_admin_request(request)
    user_id = getattr(request.state, "user_id", "")
    with get_conn() as conn:
        configured = bool(config_password_hash(conn))
    return {
        "configured": configured,
        "unlocked": configured and verify_config_access_token(
            request.cookies.get(CONFIG_ACCESS_COOKIE_NAME, ""), user_id
        ),
    }


@router.post("/api/auth/config-access/setup")
def setup_config_access(payload: ConfigPasswordPayload, request: Request) -> JSONResponse:
    require_admin_request(request)
    password = payload.password.strip()
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="二级密码至少需要 8 个字符")
    with get_conn() as conn:
        if config_password_hash(conn):
            raise HTTPException(status_code=409, detail="二级密码已经设置")
        set_config_password(conn, password)
        conn.commit()
    return config_access_response(request)


@router.post("/api/auth/config-access/unlock")
def unlock_config_access(payload: ConfigPasswordPayload, request: Request) -> JSONResponse:
    require_admin_request(request)
    with get_conn() as conn:
        password_hash = config_password_hash(conn)
    if not password_hash:
        raise HTTPException(status_code=409, detail="请先设置配置中心二级密码")
    if not verify_password(payload.password, password_hash):
        raise HTTPException(status_code=403, detail="二级密码错误")
    return config_access_response(request)


@router.post("/api/auth/config-access/lock")
def lock_config_access(request: Request) -> JSONResponse:
    require_admin_request(request)
    response = JSONResponse({"ok": True})
    response.delete_cookie(
        CONFIG_ACCESS_COOKIE_NAME, path="/", secure=cookie_secure(), httponly=True, samesite="lax"
    )
    return response


@router.post("/api/auth/logout")
def logout() -> JSONResponse:
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE_NAME, path="/", secure=cookie_secure(), httponly=True, samesite="lax")
    response.delete_cookie(
        CONFIG_ACCESS_COOKIE_NAME, path="/", secure=cookie_secure(), httponly=True, samesite="lax"
    )
    return response


def config_access_response(request: Request) -> JSONResponse:
    require_admin_request(request)
    user_id = getattr(request.state, "user_id", "")
    if not user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")
    response = JSONResponse({"ok": True})
    response.set_cookie(
        CONFIG_ACCESS_COOKIE_NAME,
        create_config_access_token(user_id),
        max_age=CONFIG_ACCESS_TTL_SECONDS,
        httponly=True,
        secure=cookie_secure(),
        samesite="lax",
        path="/",
    )
    return response


def require_admin_request(request: Request) -> None:
    if getattr(request.state, "user_role", "") != ROLE_ADMIN:
        raise HTTPException(status_code=403, detail="仅管理员可以访问配置中心")


def safe_next_path(value: str) -> str:
    clean = str(value or "/chat").strip()
    return clean if clean.startswith("/") and not clean.startswith("//") else "/chat"
