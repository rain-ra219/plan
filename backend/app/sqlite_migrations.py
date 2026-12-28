"""Additive upgrades for existing SQLite installations."""
import sqlite3


def migrate_db(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS login_attempts (scope TEXT NOT NULL, created_at REAL NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_login_attempts_scope_time ON login_attempts(scope, created_at)")
    conn.execute("CREATE TABLE IF NOT EXISTS chat_request_slots (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at REAL NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS chat_request_usage (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, created_at REAL NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_usage_user_time ON chat_request_usage(user_id, created_at)")
    # Expiry sweeps have no user/scope predicate, so compound indexes cannot serve them.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_login_expiry ON login_attempts(created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_usage_expiry ON chat_request_usage(created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_slot_expiry ON chat_request_slots(expires_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_slot_owner ON chat_request_slots(user_id)")
    ensure_columns(conn, "task_queue", {
        "lease_owner": "TEXT",
        "lease_expires_at": "TEXT",
    })
    conn.execute("CREATE INDEX IF NOT EXISTS idx_queue_running_lease ON task_queue(lease_expires_at) WHERE status='running'")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_started ON workflow_runs(started_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_logs_started ON task_logs(started_at)")
    ensure_columns(
        conn,
        "leads",
        {
            "contact_person": "TEXT",
        },
    )
    ensure_columns(
        conn,
        "customers",
        {
            "contact_person": "TEXT",
            "source_platform": "TEXT",
            "latest_raw_content": "TEXT",
            "customer_status": "TEXT",
            "key_reason": "TEXT",
        },
    )
    ensure_columns(
        conn,
        "mcp_servers",
        {
            "last_connected_at": "TEXT",
            "tools_json": "TEXT NOT NULL DEFAULT '[]'",
            "auth_type": "TEXT NOT NULL DEFAULT 'none'",
            "auth_token": "TEXT NOT NULL DEFAULT ''",
            "protocol_version": "TEXT NOT NULL DEFAULT ''",
            "protocol_mode": "TEXT NOT NULL DEFAULT ''",
            "server_info_json": "TEXT NOT NULL DEFAULT '{}'",
            "capabilities_json": "TEXT NOT NULL DEFAULT '{}'",
            "instructions": "TEXT NOT NULL DEFAULT ''",
        },
    )
    ensure_columns(
        conn,
        "mcp_tool_mappings",
        {
            "chat_enabled": "INTEGER NOT NULL DEFAULT 0",
            "read_only": "INTEGER NOT NULL DEFAULT 1",
            "allowed_roles_json": "TEXT NOT NULL DEFAULT '[\"admin\"]'",
        },
    )
    ensure_columns(
        conn,
        "product_tasks",
        {
            "main_image_asset_id": "TEXT",
        },
    )
    ensure_columns(
        conn,
        "intake_listener_state",
        {
            "name": "TEXT NOT NULL DEFAULT '飞书 CSV 监听'",
            "base_id": "TEXT",
            "table_config_id": "TEXT",
            "workflow_id": "TEXT NOT NULL DEFAULT 'lead-import-to-feishu'",
            "status_field": "TEXT NOT NULL DEFAULT '处理状态'",
            "file_field": "TEXT NOT NULL DEFAULT 'CSV 文件'",
            "submitter_field": "TEXT NOT NULL DEFAULT '提交人'",
            "note_field": "TEXT NOT NULL DEFAULT '提交说明'",
            "product_name_field": "TEXT NOT NULL DEFAULT '商品名称'",
            "product_category_field": "TEXT NOT NULL DEFAULT '商品分类'",
            "product_image_field": "TEXT NOT NULL DEFAULT '产品图'",
            "prompt_field": "TEXT NOT NULL DEFAULT '图片提示词'",
            "aspect_ratio_field": "TEXT NOT NULL DEFAULT '生成比例'",
            "reference_image_field": "TEXT NOT NULL DEFAULT '参考图片'",
            "product_description_field": "TEXT NOT NULL DEFAULT '产品图描述'",
            "reference_style_field": "TEXT NOT NULL DEFAULT '参考图风格描述'",
            "final_prompt_field": "TEXT NOT NULL DEFAULT '最终提示词'",
            "result_field": "TEXT NOT NULL DEFAULT '处理结果'",
            "run_id_field": "TEXT NOT NULL DEFAULT '工作流ID'",
            "error_field": "TEXT NOT NULL DEFAULT '错误信息'",
            "processed_at_field": "TEXT NOT NULL DEFAULT '处理时间'",
            "pending_value": "TEXT NOT NULL DEFAULT '待处理'",
            "processing_value": "TEXT NOT NULL DEFAULT '处理中'",
            "success_value": "TEXT NOT NULL DEFAULT '处理成功'",
            "partial_value": "TEXT NOT NULL DEFAULT '部分成功'",
            "failed_value": "TEXT NOT NULL DEFAULT '处理失败'",
        },
    )


def ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, column_type in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {column_type}")
