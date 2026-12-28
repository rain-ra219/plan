CREATE TABLE IF NOT EXISTS modules (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'unknown',
    last_error TEXT,
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    manifest_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS capabilities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    provider_module_id TEXT NOT NULL,
    fallback_module_id TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(provider_module_id) REFERENCES modules(id),
    FOREIGN KEY(fallback_module_id) REFERENCES modules(id)
);

CREATE TABLE IF NOT EXISTS module_configs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    module_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    is_secret INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(module_id, key),
    FOREIGN KEY(module_id) REFERENCES modules(id)
);

CREATE TABLE IF NOT EXISTS model_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    purpose TEXT NOT NULL DEFAULT 'default',
    base_url TEXT NOT NULL DEFAULT '',
    api_key TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    auth_mode TEXT NOT NULL DEFAULT 'bearer',
    provider_mode TEXT NOT NULL DEFAULT 'chat',
    enabled INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    definition_json TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_runs (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    status TEXT NOT NULL,
    input_summary TEXT,
    output_summary TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    duration_ms INTEGER,
    error_message TEXT,
    FOREIGN KEY(workflow_id) REFERENCES workflows(id)
);

CREATE TABLE IF NOT EXISTS task_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    workflow_id TEXT NOT NULL,
    workflow_run_id TEXT NOT NULL,
    module_id TEXT NOT NULL,
    capability TEXT NOT NULL,
    input_summary TEXT,
    output_summary TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    status TEXT NOT NULL,
    error_message TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(workflow_id) REFERENCES workflows(id),
    FOREIGN KEY(workflow_run_id) REFERENCES workflow_runs(id),
    FOREIGN KEY(module_id) REFERENCES modules(id)
);

CREATE TABLE IF NOT EXISTS task_queue (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_key TEXT NOT NULL UNIQUE,
    workflow_id TEXT NOT NULL,
    listener_id TEXT,
    intake_run_id TEXT,
    remote_record_id TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    output_summary TEXT,
    workflow_run_id TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    priority INTEGER NOT NULL DEFAULT 100,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 1,
    run_after TEXT,
    locked_at TEXT,
    started_at TEXT,
    ended_at TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(workflow_id) REFERENCES workflows(id),
    FOREIGN KEY(listener_id) REFERENCES intake_listener_state(id),
    FOREIGN KEY(intake_run_id) REFERENCES intake_runs(id),
    FOREIGN KEY(workflow_run_id) REFERENCES workflow_runs(id)
);

CREATE INDEX IF NOT EXISTS idx_task_queue_status_priority
ON task_queue(status, priority, created_at);

CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    path TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leads (
    id TEXT PRIMARY KEY,
    lead_key TEXT NOT NULL UNIQUE,
    source_platform TEXT,
    inquiry_time TEXT,
    customer_name TEXT,
    contact_person TEXT,
    region TEXT,
    contact TEXT,
    product_title TEXT,
    raw_content TEXT,
    product TEXT,
    quantity TEXT,
    demand TEXT,
    missing_info TEXT,
    intent_level TEXT,
    suggested_reply TEXT,
    customer_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '待处理',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    id TEXT PRIMARY KEY,
    customer_name TEXT,
    contact_person TEXT,
    region TEXT,
    contact TEXT,
    source_platform TEXT,
    lead_count INTEGER NOT NULL DEFAULT 0,
    pending_count INTEGER NOT NULL DEFAULT 0,
    latest_inquiry_time TEXT,
    latest_raw_content TEXT,
    customer_status TEXT,
    key_reason TEXT,
    summary TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS product_tasks (
    id TEXT PRIMARY KEY,
    product_name TEXT,
    product_category TEXT,
    product_image TEXT,
    reference_image TEXT,
    prompt TEXT,
    main_image_ratio TEXT,
    detail_page_ratio TEXT,
    main_image_status TEXT,
    detail_page_status TEXT,
    copy_status TEXT,
    main_image_asset_id TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS generated_assets (
    id TEXT PRIMARY KEY,
    product_task_id TEXT,
    asset_type TEXT NOT NULL,
    path TEXT NOT NULL,
    prompt TEXT,
    module_id TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(product_task_id) REFERENCES product_tasks(id),
    FOREIGN KEY(module_id) REFERENCES modules(id)
);

CREATE TABLE IF NOT EXISTS feishu_bases (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    app_token TEXT NOT NULL UNIQUE,
    description TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feishu_tables (
    id TEXT PRIMARY KEY,
    base_id TEXT NOT NULL,
    name TEXT NOT NULL,
    table_id TEXT NOT NULL,
    purpose TEXT NOT NULL DEFAULT '',
    field_mapping_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(base_id, table_id),
    FOREIGN KEY(base_id) REFERENCES feishu_bases(id)
);

CREATE TABLE IF NOT EXISTS external_record_mappings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    module_id TEXT NOT NULL,
    source_table TEXT NOT NULL,
    local_record_id TEXT NOT NULL,
    remote_app_token TEXT,
    remote_table_id TEXT NOT NULL,
    remote_record_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(module_id, source_table, local_record_id),
    FOREIGN KEY(module_id) REFERENCES modules(id)
);

CREATE TABLE IF NOT EXISTS intake_listener_state (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '飞书 CSV 监听',
    base_id TEXT,
    table_config_id TEXT,
    workflow_id TEXT NOT NULL DEFAULT 'lead-import-to-feishu',
    enabled INTEGER NOT NULL DEFAULT 0,
    interval_seconds INTEGER NOT NULL DEFAULT 60,
    status TEXT NOT NULL DEFAULT 'stopped',
    last_scan_at TEXT,
    next_scan_at TEXT,
    last_error TEXT,
    status_field TEXT NOT NULL DEFAULT '处理状态',
    file_field TEXT NOT NULL DEFAULT 'CSV 文件',
    submitter_field TEXT NOT NULL DEFAULT '提交人',
    note_field TEXT NOT NULL DEFAULT '提交说明',
    product_name_field TEXT NOT NULL DEFAULT '商品名称',
    product_category_field TEXT NOT NULL DEFAULT '商品分类',
    product_image_field TEXT NOT NULL DEFAULT '产品图',
    prompt_field TEXT NOT NULL DEFAULT '图片提示词',
    aspect_ratio_field TEXT NOT NULL DEFAULT '生成比例',
    reference_image_field TEXT NOT NULL DEFAULT '参考图片',
    product_description_field TEXT NOT NULL DEFAULT '产品图描述',
    reference_style_field TEXT NOT NULL DEFAULT '参考图风格描述',
    final_prompt_field TEXT NOT NULL DEFAULT '最终提示词',
    result_field TEXT NOT NULL DEFAULT '处理结果',
    run_id_field TEXT NOT NULL DEFAULT '工作流ID',
    error_field TEXT NOT NULL DEFAULT '错误信息',
    processed_at_field TEXT NOT NULL DEFAULT '处理时间',
    pending_value TEXT NOT NULL DEFAULT '待处理',
    processing_value TEXT NOT NULL DEFAULT '处理中',
    success_value TEXT NOT NULL DEFAULT '处理成功',
    partial_value TEXT NOT NULL DEFAULT '部分成功',
    failed_value TEXT NOT NULL DEFAULT '处理失败',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(base_id) REFERENCES feishu_bases(id),
    FOREIGN KEY(table_config_id) REFERENCES feishu_tables(id),
    FOREIGN KEY(workflow_id) REFERENCES workflows(id)
);

CREATE TABLE IF NOT EXISTS intake_runs (
    id TEXT PRIMARY KEY,
    listener_id TEXT NOT NULL,
    trigger_type TEXT NOT NULL,
    status TEXT NOT NULL,
    scanned_count INTEGER NOT NULL DEFAULT 0,
    processed_count INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    partial_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    input_summary TEXT,
    output_summary TEXT,
    error_message TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    duration_ms INTEGER,
    FOREIGN KEY(listener_id) REFERENCES intake_listener_state(id)
);

CREATE TABLE IF NOT EXISTS intake_record_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    intake_run_id TEXT NOT NULL,
    remote_record_id TEXT NOT NULL,
    filename TEXT,
    submitted_by TEXT,
    note TEXT,
    workflow_run_id TEXT,
    status TEXT NOT NULL,
    error_message TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(intake_run_id) REFERENCES intake_runs(id),
    FOREIGN KEY(workflow_run_id) REFERENCES workflow_runs(id)
);

CREATE TABLE IF NOT EXISTS mcp_servers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    transport TEXT NOT NULL DEFAULT 'http',
    endpoint_url TEXT NOT NULL,
    auth_type TEXT NOT NULL DEFAULT 'none',
    auth_token TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'unknown',
    last_error TEXT,
    last_connected_at TEXT,
    tools_json TEXT NOT NULL DEFAULT '[]',
    protocol_version TEXT NOT NULL DEFAULT '',
    protocol_mode TEXT NOT NULL DEFAULT '',
    server_info_json TEXT NOT NULL DEFAULT '{}',
    capabilities_json TEXT NOT NULL DEFAULT '{}',
    instructions TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mcp_tool_mappings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    capability TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    chat_enabled INTEGER NOT NULL DEFAULT 0,
    read_only INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(server_id, tool_name, capability),
    FOREIGN KEY(server_id) REFERENCES mcp_servers(id)
);

CREATE TABLE IF NOT EXISTS mcp_call_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    capability TEXT,
    input_summary TEXT,
    output_summary TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    status TEXT NOT NULL,
    error_message TEXT,
    FOREIGN KEY(server_id) REFERENCES mcp_servers(id)
);
