from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..organization import account_changed, directory, profile
from ..auth import ROLE_ADMIN, ROLE_USER, create_user_id, ensure_auth_schema, hash_password
from ..departments import Department
from ..database import get_conn, now_iso


router = APIRouter()


class UserCreatePayload(BaseModel):
    department: Department = ""
    username: str = ""
    password: str = ""
    role: str = ROLE_USER
    knowledgeBaseIds: list[str] = Field(default_factory=list)


class UserUpdatePayload(BaseModel):
    department: Department | None = None
    username: str | None = None
    password: str | None = None
    role: str | None = None
    enabled: bool | None = None
    knowledgeBaseIds: list[str] | None = None


class PublicChatSettingsPayload(BaseModel):
    modelProfileId: str = ""


def require_admin(request: Request) -> None:
    if getattr(request.state, "user_role", "") != ROLE_ADMIN:
        raise HTTPException(status_code=403, detail="仅管理员可以执行此操作")


def ensure_user_knowledge_access_schema(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='user_knowledge_base_access'").fetchone():
        return
    from tools.knowledge_base.schema import ensure_schema as ensure_knowledge_schema

    ensure_auth_schema(conn)
    ensure_knowledge_schema(conn)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS user_knowledge_base_access (
            user_id TEXT NOT NULL,
            knowledge_base_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (user_id, knowledge_base_id),
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_user_knowledge_access_base
        ON user_knowledge_base_access(knowledge_base_id, user_id);
        """
    )


def user_knowledge_base_ids(conn: sqlite3.Connection, user_id: str) -> list[str]:
    from ..catalog import TEAMS, policy, team_for
    ids = assigned_bases(conn,user_id)
    team = team_for(conn,user_id)
    scope = policy(conn,team)["bases"] if team in TEAMS else None
    return ids if scope is None else [i for i in ids if i in scope]


def assigned_bases(conn: sqlite3.Connection, user_id: str) -> list[str]:
    ensure_user_knowledge_access_schema(conn)
    return [
        str(row["knowledge_base_id"])
        for row in conn.execute(
            """
            SELECT access.knowledge_base_id
            FROM user_knowledge_base_access access
            JOIN knowledge_bases kb ON kb.id = access.knowledge_base_id
            WHERE access.user_id = ?
            ORDER BY kb.updated_at DESC, kb.name ASC
            """,
            (user_id,),
        ).fetchall()
    ]


def user_dict(conn: sqlite3.Connection, row: sqlite3.Row, hr=False) -> dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "department": row["department"],
        "enabled": bool(row["enabled"]),
        "avatar": row["avatar"] or "",
        "lastLoginAt": row["last_login_at"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "knowledgeBaseIds": [] if hr else assigned_bases(conn, str(row["id"])),
    }


def clean_knowledge_base_ids(conn: sqlite3.Connection, values: list[str]) -> list[str]:
    knowledge_base_ids = list(dict.fromkeys(item.strip() for item in values if item.strip()))
    if not knowledge_base_ids:
        return []
    placeholders = ",".join("?" for _ in knowledge_base_ids)
    rows = conn.execute(
        f"SELECT id FROM knowledge_bases WHERE id IN ({placeholders})",
        knowledge_base_ids,
    ).fetchall()
    existing = {str(row["id"]) for row in rows}
    if existing != set(knowledge_base_ids):
        raise HTTPException(status_code=400, detail="所选知识库不存在")
    return knowledge_base_ids


def replace_user_knowledge_base_access(
    conn: sqlite3.Connection,
    user_id: str,
    role: str,
    knowledge_base_ids: list[str],
) -> None:
    conn.execute("DELETE FROM user_knowledge_base_access WHERE user_id = ?", (user_id,))
    if role != ROLE_USER:
        return
    current = now_iso()
    conn.executemany(
        """
        INSERT INTO user_knowledge_base_access (user_id, knowledge_base_id, created_at)
        VALUES (?, ?, ?)
        """,
        [(user_id, knowledge_base_id, current) for knowledge_base_id in knowledge_base_ids],
    )


def clean_username(value: str) -> str:
    username = value.strip()
    if len(username) < 2 or len(username) > 40:
        raise HTTPException(status_code=400, detail="用户名长度需要在 2 到 40 个字符之间")
    return username


def clean_password(value: str) -> str:
    password = value.strip()
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="密码至少需要 8 个字符")
    return password


def clean_role(value: str) -> str:
    role = value.strip().lower()
    if role not in {ROLE_ADMIN, ROLE_USER}:
        raise HTTPException(status_code=400, detail="角色只能是 admin 或 user")
    return role


def load_user(conn: sqlite3.Connection, user_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="用户不存在")
    return row


def ensure_admin_remains(conn: sqlite3.Connection, row: sqlite3.Row, next_role: str, next_enabled: bool) -> None:
    removes_admin = row["role"] == ROLE_ADMIN and bool(row["enabled"]) and (
        next_role != ROLE_ADMIN or not next_enabled
    )
    if not removes_admin:
        return
    count = conn.execute(
        "SELECT COUNT(*) AS count FROM users WHERE role = 'admin' AND enabled = 1"
    ).fetchone()["count"]
    if int(count) <= 1:
        raise HTTPException(status_code=400, detail="必须至少保留一个启用的管理员")


def account_manager(request: Request, payload=None):
    if getattr(request.state, "user_role", "") == ROLE_ADMIN:
        return False
    if getattr(request.state, "department", "") != "hr":
        raise HTTPException(403, "没有员工管理权限")
    if payload and (payload.role not in (None, ROLE_USER) or payload.knowledgeBaseIds is not None
                    and "knowledgeBaseIds" in payload.model_fields_set):
        raise HTTPException(403, "人事只能维护员工账号，不能授予管理员或知识库权限")
    return True


def protect_target(conn, request, user_id, hr):
    conn.execute("BEGIN IMMEDIATE")
    if hr:
        current = load_user(conn, request.state.user_id)
        if not current["enabled"] or current["department"] != "hr" or current["role"] != ROLE_USER:
            raise HTTPException(403, "人事权限已变更")
    row = load_user(conn, user_id)
    if hr and (row["role"] != ROLE_USER or user_id == request.state.user_id or user_id == "user_admin"
               or profile(directory(conn), user_id, row["role"], row["department"])["orgRole"] != "employee"):
        raise HTTPException(403, "不能管理该账号")
    return row


@router.get("/api/admin/users")
def list_users(request: Request, keyword: str = "") -> list[dict[str, Any]]:
    hr = account_manager(request)
    with get_conn() as conn:
        ensure_user_knowledge_access_schema(conn)
        clean_keyword = keyword.strip()
        if clean_keyword:
            rows = conn.execute(
                """
                SELECT * FROM users
                WHERE username LIKE ? OR role LIKE ?
                ORDER BY updated_at DESC
                """,
                (f"%{clean_keyword}%", f"%{clean_keyword}%"),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM users ORDER BY updated_at DESC").fetchall()
        org = directory(conn)
        return [user_dict(conn, row, hr) for row in rows if not hr or (
            row["id"] != "user_admin" and profile(org, row["id"], row["role"], row["department"])["orgRole"] == "employee")]


@router.post("/api/admin/users")
def create_user(payload: UserCreatePayload, request: Request) -> dict[str, Any]:
    hr = account_manager(request, payload)
    username = clean_username(payload.username)
    password = clean_password(payload.password)
    role = clean_role(payload.role)
    if role == ROLE_ADMIN:
        raise HTTPException(403, "仅保留现有管理员账号")
    if hr and not payload.department:
        raise HTTPException(400, "请选择员工部门")
    current = now_iso()
    with get_conn() as conn:
        ensure_user_knowledge_access_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        if hr:
            actor = load_user(conn, request.state.user_id)
            if not actor["enabled"] or actor["department"] != "hr" or actor["role"] != ROLE_USER:
                raise HTTPException(403, "人事权限已变更")
        knowledge_base_ids = clean_knowledge_base_ids(conn, payload.knowledgeBaseIds)
        try:
            user_id = create_user_id()
            conn.execute(
                """
                INSERT INTO users (
                    id, username, password_hash, role, enabled, avatar, created_at, updated_at, department
                ) VALUES (?, ?, ?, ?, 1, '', ?, ?, ?)
                """,
                (user_id, username, hash_password(password), role, current, current, payload.department),
            )
            replace_user_knowledge_base_access(conn, user_id, role, knowledge_base_ids)
            account_changed(conn, user_id)
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="用户名已经存在") from exc
        return user_dict(conn, load_user(conn, user_id), hr)


@router.put("/api/admin/users/{user_id}")
def update_user(user_id: str, payload: UserUpdatePayload, request: Request) -> dict[str, Any]:
    hr = account_manager(request, payload)
    current_user_id = getattr(request.state, "user_id", "")
    with get_conn() as conn:
        ensure_user_knowledge_access_schema(conn)
        row = protect_target(conn, request, user_id, hr)
        username = clean_username(payload.username) if payload.username is not None else row["username"]
        role = clean_role(payload.role) if payload.role is not None else row["role"]
        if user_id == current_user_id and role != row["role"]:
            raise HTTPException(400, "不能变更自己的管理员身份")
        if role != row["role"]:
            raise HTTPException(403, "不允许变更管理员身份")
        department = row["department"] if payload.department is None else payload.department
        if role == ROLE_ADMIN:
            department = ""
        if hr and not department and payload.department is not None:
            raise HTTPException(400, "请选择员工部门")
        changed = department != row["department"]
        enabled = bool(payload.enabled) if payload.enabled is not None else bool(row["enabled"])
        if user_id == current_user_id and (role != ROLE_ADMIN or not enabled):
            raise HTTPException(status_code=400, detail="不能停用当前账号或移除自己的管理员角色")
        ensure_admin_remains(conn, row, role, enabled)
        password_hash = row["password_hash"]
        if payload.password is not None and payload.password.strip():
            password_hash = hash_password(clean_password(payload.password))
        knowledge_base_ids = (
            clean_knowledge_base_ids(conn, payload.knowledgeBaseIds)
            if payload.knowledgeBaseIds is not None
            else ([] if changed else assigned_bases(conn, user_id))
        )
        try:
            conn.execute(
                """
                UPDATE users
                SET username = ?, password_hash = ?, role = ?, enabled = ?, updated_at = ?,
                    department = ?, session_version = session_version + ?
                WHERE id = ?
                """,
                (username, password_hash, role, int(enabled), now_iso(), department, int(changed), user_id),
            )
            account_changed(conn, user_id, disabled=not enabled,
                            previous_group=row["department"] if changed else None)
            replace_user_knowledge_base_access(conn, user_id, role, knowledge_base_ids)
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="用户名已经存在") from exc
        return user_dict(conn, load_user(conn, user_id), hr)


@router.delete("/api/admin/users/{user_id}")
def delete_user(user_id: str, request: Request) -> dict[str, str]:
    hr = account_manager(request)
    if user_id == getattr(request.state, "user_id", ""):
        raise HTTPException(status_code=400, detail="不能删除当前登录账号")
    with get_conn() as conn:
        ensure_user_knowledge_access_schema(conn)
        row = protect_target(conn, request, user_id, hr)
        ensure_admin_remains(conn, row, ROLE_USER, False)
        chat_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'chat_sessions'"
        ).fetchone()
        if chat_table:
            conn.execute("DELETE FROM chat_sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        account_changed(conn, user_id, remove=True)
    return {"status": "deleted", "id": user_id}


@router.get("/api/admin/public-chat-settings")
def get_public_chat_settings(request: Request) -> dict[str, Any]:
    require_admin(request)
    with get_conn() as conn:
        return public_chat_settings_dict(conn)


@router.put("/api/admin/public-chat-settings")
def update_public_chat_settings(payload: PublicChatSettingsPayload, request: Request) -> dict[str, Any]:
    require_admin(request)
    with get_conn() as conn:
        ensure_user_knowledge_access_schema(conn)
        if payload.modelProfileId and not conn.execute(
            "SELECT 1 FROM model_profiles WHERE id = ? AND enabled = 1", (payload.modelProfileId,)
        ).fetchone():
            raise HTTPException(status_code=400, detail="所选模型不存在或未启用")
        current = now_iso()
        for key, value in (("public_chat_model_profile_id", payload.modelProfileId),):
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, current),
            )
        return public_chat_settings_dict(conn)


def public_chat_settings_dict(conn: sqlite3.Connection) -> dict[str, Any]:
    ensure_user_knowledge_access_schema(conn)
    values = {
        row["key"]: row["value"]
        for row in conn.execute(
            "SELECT key, value FROM app_settings WHERE key = ?",
            ("public_chat_model_profile_id",),
        ).fetchall()
    }
    knowledge_bases = [
        {"id": row["id"], "name": row["name"]}
        for row in conn.execute("SELECT id, name FROM knowledge_bases ORDER BY updated_at DESC").fetchall()
    ]
    models = [
        {"id": row["id"], "name": row["name"], "model": row["model"], "purpose": row["purpose"]}
        for row in conn.execute(
            """
            SELECT id, name, model, purpose FROM model_profiles
            WHERE enabled = 1 AND provider_mode = 'chat' AND model != ''
            ORDER BY CASE purpose WHEN 'demo' THEN 0 WHEN 'text' THEN 1 ELSE 2 END, is_default DESC, updated_at DESC
            """
        ).fetchall()
    ]
    return {
        "modelProfileId": values.get("public_chat_model_profile_id", ""),
        "knowledgeBases": knowledge_bases,
        "models": models,
    }


def resolve_public_chat_settings(conn: sqlite3.Connection, user_id: str) -> tuple[list[str], str]:
    settings = public_chat_settings_dict(conn)
    knowledge_base_ids = user_knowledge_base_ids(conn, user_id)
    model_profile_id = settings["modelProfileId"]
    if not model_profile_id and settings["models"]:
        model_profile_id = settings["models"][0]["id"]
    if not knowledge_base_ids:
        raise HTTPException(status_code=403, detail="管理员尚未分配知识库，请联系管理员")
    if not model_profile_id:
        raise HTTPException(status_code=503, detail="管理员尚未配置用户端回答模型")
    return knowledge_base_ids, model_profile_id
