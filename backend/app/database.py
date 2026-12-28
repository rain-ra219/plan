from __future__ import annotations

import json
import os
import sqlite3
from contextlib import AbstractContextManager
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .sqlite_runtime import sqlite_session
from .sqlite_migrations import ensure_columns as ensure_columns, migrate_db


BACKEND_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("PLAN_DATA_DIR", str(BACKEND_ROOT / "data")))
STORAGE_DIR = Path(os.getenv("PLAN_STORAGE_DIR", str(BACKEND_ROOT / "storage")))
UPLOAD_DIR = STORAGE_DIR / "uploads"
DB_PATH = DATA_DIR / "platform.db"
BEIJING_TZ = ZoneInfo("Asia/Shanghai")


def now_iso() -> str:
    return datetime.now(BEIJING_TZ).isoformat(timespec="seconds")


def to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def from_json(value: str | None, fallback: Any = None) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def get_conn() -> AbstractContextManager[sqlite3.Connection]:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    mode = os.getenv("PLAN_DATABASE", "sqlite")
    if mode == "postgres":
        from .pg_runtime import pg_session
        return pg_session()
    if mode != "sqlite":
        raise RuntimeError("Unknown PLAN_DATABASE")
    return sqlite_session(DB_PATH)


def init_db() -> None:
    with get_conn() as conn:
        if getattr(conn, "postgres", False):
            from .pg_runtime import verify_schema
            verify_schema(conn)
            from tools.customer_service.inquiry import ensure_schema as ensure_inquiry_schema
            ensure_inquiry_schema(conn)
            from .departments import ensure_department
            ensure_department(conn)
            from .auth import bootstrap_admin
            bootstrap_admin(conn)
            return
        from .database_defaults import seed_defaults
        conn.executescript(Path(__file__).with_name("sqlite_schema.sql").read_text("utf8"))
        migrate_db(conn)
        seed_defaults(conn)
        from .auth import bootstrap_admin, ensure_auth_schema
        from .routers.users import ensure_user_knowledge_access_schema
        from tools.rag_chat.schema import ensure_schema as ensure_chat_schema

        ensure_auth_schema(conn)
        from .departments import ensure_department
        ensure_department(conn)
        bootstrap_admin(conn)
        ensure_chat_schema(conn)
        ensure_user_knowledge_access_schema(conn)
        from tools.commerce.schema import ensure_schema as ensure_commerce_schema
        ensure_commerce_schema(conn)
        from tools.customer_service.service import ensure_schema as ensure_support_schema
        ensure_support_schema(conn)
        from tools.customer_service.sales_assistant import ensure_schema as ensure_sales_demo_schema
        ensure_sales_demo_schema(conn)
        from tools.customer_service.inquiry import ensure_schema as ensure_inquiry_schema
        ensure_inquiry_schema(conn)
        from tools.personal_shop.schema import ensure_schema as ensure_personal_shop_schema
        ensure_personal_shop_schema(conn)
        from tools.personal_shop.media import ensure_schema as ensure_personal_shop_media_schema
        ensure_personal_shop_media_schema(conn)
        from tools.acquisition.schema import ensure_schema as ensure_acquisition_schema
        ensure_acquisition_schema(conn)


def get_model_profile_config(conn: sqlite3.Connection, purpose: str = "default") -> dict[str, str]:
    purpose = (purpose or "default").strip().lower()
    purpose_candidates = [purpose]
    if purpose in {"xhs", "prompt", "report", "text"} and purpose != "text":
        purpose_candidates.append("text")
    purpose_candidates.append("default")

    seen: set[str] = set()
    for candidate in purpose_candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        row = conn.execute(
            """
            SELECT * FROM model_profiles
            WHERE enabled = 1 AND lower(purpose) = ?
            ORDER BY is_default DESC, updated_at DESC
            LIMIT 1
            """,
            (candidate,),
        ).fetchone()
        if row:
            return model_profile_config(row)

    row = conn.execute(
        """
        SELECT * FROM model_profiles
        WHERE enabled = 1 AND is_default = 1
        ORDER BY updated_at DESC
        LIMIT 1
        """
    ).fetchone()
    if row:
        return model_profile_config(row)

    return {
        item["key"]: item["value"]
        for item in conn.execute(
            "SELECT key, value FROM module_configs WHERE module_id = 'model-provider'"
        ).fetchall()
    }


def get_model_profile_config_by_id(conn: sqlite3.Connection, profile_id: str) -> dict[str, str]:
    row = conn.execute(
        "SELECT * FROM model_profiles WHERE id = ? AND enabled = 1",
        (profile_id.strip(),),
    ).fetchone()
    if not row:
        raise ValueError("所选回答模型不存在或已停用")
    if row["provider_mode"] != "chat":
        raise ValueError("所选模型不是 Chat 回答模型")
    return model_profile_config(row)


def row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def module_manifest(row: sqlite3.Row) -> dict[str, Any]:
    result = row_to_dict(row)
    result["enabled"] = bool(result["enabled"])
    result["capabilities"] = from_json(result.pop("capabilities_json"), [])
    result["manifest"] = from_json(result.pop("manifest_json"), {})
    return result


def capability_dict(row: sqlite3.Row) -> dict[str, Any]:
    result = row_to_dict(row)
    result["enabled"] = bool(result["enabled"])
    return result


def workflow_dict(row: sqlite3.Row) -> dict[str, Any]:
    result = row_to_dict(row)
    result["enabled"] = bool(result["enabled"])
    result["definition"] = from_json(result.pop("definition_json"), {})
    return result


def task_queue_dict(row: sqlite3.Row) -> dict[str, Any]:
    result = row_to_dict(row)
    result["payload"] = from_json(result.pop("payload_json"), {})
    result["output"] = from_json(result.pop("output_summary"), {})
    return result


def model_profile_config(row: sqlite3.Row) -> dict[str, str]:
    return {
        "apiKey": row["api_key"],
        "baseUrl": row["base_url"],
        "model": row["model"],
        "authMode": row["auth_mode"],
        "providerMode": row["provider_mode"],
        "profileId": row["id"],
        "profileName": row["name"],
        "purpose": row["purpose"],
    }


def model_profile_dict(row: sqlite3.Row, reveal: bool = False) -> dict[str, Any]:
    result = row_to_dict(row)
    api_key = result.pop("api_key", "")
    result["baseUrl"] = result.pop("base_url")
    result["apiKey"] = api_key if reveal or not api_key else "********"
    result["authMode"] = result.pop("auth_mode")
    result["providerMode"] = result.pop("provider_mode")
    result["enabled"] = bool(result["enabled"])
    result["isDefault"] = bool(result.pop("is_default"))
    result["createdAt"] = result.pop("created_at")
    result["updatedAt"] = result.pop("updated_at")
    return result


def feishu_base_dict(row: sqlite3.Row) -> dict[str, Any]:
    result = row_to_dict(row)
    result["enabled"] = bool(result["enabled"])
    return result


def feishu_table_dict(row: sqlite3.Row) -> dict[str, Any]:
    result = row_to_dict(row)
    result["field_mapping"] = from_json(result.pop("field_mapping_json"), {})
    return result


def intake_listener_dict(row: sqlite3.Row) -> dict[str, Any]:
    result = row_to_dict(row)
    result["enabled"] = bool(result["enabled"])
    return result


def mcp_server_dict(row: sqlite3.Row) -> dict[str, Any]:
    result = row_to_dict(row)
    result["enabled"] = bool(result["enabled"])
    result["tools"] = from_json(result.pop("tools_json"), [])
    result["server_info"] = from_json(result.pop("server_info_json"), {})
    result["capabilities"] = from_json(result.pop("capabilities_json"), {})
    result["has_auth_token"] = bool(result.pop("auth_token", ""))
    return result


def mcp_mapping_dict(row: sqlite3.Row) -> dict[str, Any]:
    result = row_to_dict(row)
    result["enabled"] = bool(result["enabled"])
    result["chat_enabled"] = bool(result["chat_enabled"])
    result["read_only"] = bool(result["read_only"])
    result["allowed_roles"] = from_json(result.pop("allowed_roles_json", "[]"), [])
    return result


def mcp_call_log_dict(row: sqlite3.Row) -> dict[str, Any]:
    result = row_to_dict(row)
    result["input"] = from_json(result.pop("input_summary"), {})
    result["output"] = from_json(result.pop("output_summary"), {})
    return result
