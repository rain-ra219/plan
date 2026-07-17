from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from ..auth import (
    COOKIE_NAME,
    SESSION_TTL_SECONDS,
    authentication_ready,
    configured_username,
    create_session_token,
    verify_login,
    verify_session_token,
)


router = APIRouter()


class LoginPayload(BaseModel):
    username: str = ""
    password: str = ""
    next: str = "/"


@router.get("/auth/login", response_class=HTMLResponse)
def login_page() -> str:
    return LOGIN_PAGE


@router.post("/api/auth/login")
def login(payload: LoginPayload) -> JSONResponse:
    if not authentication_ready():
        raise HTTPException(status_code=503, detail="管理员登录尚未配置")
    if not verify_login(payload.username, payload.password):
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    next_path = safe_next_path(payload.next)
    response = JSONResponse({"ok": True, "next": next_path})
    response.set_cookie(
        COOKIE_NAME,
        create_session_token(configured_username()),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    return response


@router.get("/api/auth/check")
def check_session(request: Request) -> Response:
    if verify_session_token(request.cookies.get(COOKIE_NAME, "")):
        return Response(status_code=204)
    requested_path = request.headers.get("x-forwarded-uri", "/")
    next_path = safe_next_path(requested_path)
    return RedirectResponse(f"/auth/login?next={quote(next_path, safe='')}", status_code=302)


@router.post("/api/auth/logout")
def logout() -> JSONResponse:
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE_NAME, path="/", secure=True, httponly=True, samesite="lax")
    return response


def safe_next_path(value: str) -> str:
    clean = str(value or "/").strip()
    return clean if clean.startswith("/") and not clean.startswith("//") else "/"


LOGIN_PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>登录 · AI 自动化控制台</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: #f3f6fb; color: #122033; font-family: Inter, "Microsoft YaHei", sans-serif; }
    main { width: min(420px, calc(100% - 32px)); padding: 34px; border: 1px solid #dce5f0; border-radius: 18px; background: white; box-shadow: 0 18px 60px rgba(30, 55, 90, .12); }
    .brand { display: flex; align-items: center; gap: 12px; margin-bottom: 28px; }
    .logo { display: grid; place-items: center; width: 42px; height: 42px; border-radius: 12px; background: #13b8a6; color: white; font-weight: 800; }
    h1 { margin: 0; font-size: 23px; }
    p { margin: 6px 0 0; color: #65758b; font-size: 14px; }
    label { display: block; margin: 18px 0 7px; font-size: 14px; font-weight: 650; }
    input { width: 100%; height: 45px; padding: 0 13px; border: 1px solid #cbd7e6; border-radius: 10px; font: inherit; outline: none; }
    input:focus { border-color: #0aa896; box-shadow: 0 0 0 3px rgba(19, 184, 166, .13); }
    button { width: 100%; height: 46px; margin-top: 24px; border: 0; border-radius: 10px; background: #0c9f90; color: white; font: inherit; font-weight: 700; cursor: pointer; }
    button:disabled { opacity: .65; cursor: wait; }
    #error { min-height: 20px; margin-top: 13px; color: #c43c3c; font-size: 13px; }
  </style>
</head>
<body>
  <main>
    <div class="brand"><div class="logo">AI</div><div><h1>自动化控制台 Lite</h1><p>管理员安全登录</p></div></div>
    <form id="login-form">
      <label for="username">用户名</label><input id="username" name="username" autocomplete="username" required />
      <label for="password">密码</label><input id="password" name="password" type="password" autocomplete="current-password" required />
      <button id="submit" type="submit">登录</button><div id="error"></div>
    </form>
  </main>
  <script>
    const form = document.getElementById('login-form');
    const button = document.getElementById('submit');
    const error = document.getElementById('error');
    form.addEventListener('submit', async (event) => {
      event.preventDefault(); button.disabled = true; error.textContent = '';
      const next = new URLSearchParams(window.location.search).get('next') || '/';
      try {
        const response = await fetch('/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin', body: JSON.stringify({ username: form.username.value, password: form.password.value, next }) });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || '登录失败');
        window.location.assign(data.next || '/');
      } catch (reason) { error.textContent = reason instanceof Error ? reason.message : '登录失败'; button.disabled = false; }
    });
  </script>
</body>
</html>"""
