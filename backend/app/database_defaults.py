"""Initialize the built-in SQLite catalog without changing operator settings."""
import os
import sqlite3

from .database import now_iso, to_json
from .default_modules import default_modules


def seed_feishu_registry(conn: sqlite3.Connection, current: str) -> None:
    config = {
        item["key"]: item["value"]
        for item in conn.execute(
            "SELECT key, value FROM module_configs WHERE module_id = 'feishu-sync'"
        ).fetchall()
    }
    config.setdefault("appToken", os.getenv("FEISHU_BITABLE_APP_TOKEN", ""))
    config.setdefault("leadTableId", os.getenv("FEISHU_BITABLE_TABLE_ID", ""))
    config.setdefault("customerTableId", os.getenv("FEISHU_CUSTOMER_TABLE_ID", ""))
    config.setdefault("intakeTableId", os.getenv("FEISHU_INTAKE_TABLE_ID", ""))

    app_token = config.get("appToken", "").strip()
    if not app_token:
        return

    base_id = stable_id("base", app_token)
    conn.execute(
        """
        INSERT INTO feishu_bases (
            id, name, app_token, description, enabled, created_at, updated_at
        ) VALUES (?, '默认销售自动化 Base', ?, '从旧飞书同步配置自动迁移', 1, ?, ?)
        ON CONFLICT(app_token) DO UPDATE SET updated_at = excluded.updated_at
        """,
        (base_id, app_token, current, current),
    )
    base_row = conn.execute("SELECT id FROM feishu_bases WHERE app_token = ?", (app_token,)).fetchone()
    if base_row:
        base_id = base_row["id"]

    legacy_tables = [
        ("线索明细表", config.get("leadTableId", ""), "lead_detail"),
        ("客户表", config.get("customerTableId", ""), "customer"),
        ("CSV 提交任务表", config.get("intakeTableId", ""), "csv_intake"),
    ]
    created_tables: dict[str, str] = {}
    for name, table_id, purpose in legacy_tables:
        table_id = table_id.strip()
        if not table_id:
            continue
        table_config_id = stable_id("tblcfg", f"{base_id}:{table_id}")
        conn.execute(
            """
            INSERT INTO feishu_tables (
                id, base_id, name, table_id, purpose, field_mapping_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, '{}', ?, ?)
            ON CONFLICT(base_id, table_id) DO UPDATE SET
                name = excluded.name,
                purpose = excluded.purpose,
                updated_at = excluded.updated_at
            """,
            (table_config_id, base_id, name, table_id, purpose, current, current),
        )
        row = conn.execute(
            "SELECT id FROM feishu_tables WHERE base_id = ? AND table_id = ?",
            (base_id, table_id),
        ).fetchone()
        if row:
            created_tables[purpose] = row["id"]

    intake_table_id = created_tables.get("csv_intake")
    if intake_table_id:
        conn.execute(
            """
            UPDATE intake_listener_state
            SET base_id = COALESCE(base_id, ?),
                table_config_id = COALESCE(table_config_id, ?),
                workflow_id = COALESCE(workflow_id, 'lead-import-to-feishu'),
                updated_at = ?
            WHERE id = 'feishu-form-csv'
            """,
            (base_id, intake_table_id, current),
        )


def stable_id(prefix: str, value: str) -> str:
    import hashlib

    return f"{prefix}_{hashlib.sha1(value.encode('utf-8')).hexdigest()[:12]}"


def seed_defaults(conn: sqlite3.Connection) -> None:
    current = now_iso()
    seed_modules(conn, current)
    seed_capabilities(conn, current)
    seed_workflows(conn, current)
    seed_feishu_registry(conn, current)
    seed_model_profiles(conn, current)


def seed_modules(conn, current):
    for module in default_modules():
        manifest = {
            "id": module["id"],
            "name": module["name"],
            "version": module["version"],
            "enabled": module["enabled"],
            "capabilities": module["capabilities"],
            "configSchema": module["configSchema"],
        }
        conn.execute(
            """
            INSERT OR IGNORE INTO modules (
                id, name, version, enabled, status, capabilities_json, manifest_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                module["id"],
                module["name"],
                module["version"],
                int(module["enabled"]),
                module["status"],
                to_json(module["capabilities"]),
                to_json(manifest),
                current,
                current,
            ),
        )
        conn.execute(
            """
            UPDATE modules
            SET name = ?, version = ?, capabilities_json = ?, manifest_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                module["name"],
                module["version"],
                to_json(module["capabilities"]),
                to_json(manifest),
                current,
                module["id"],
            ),
        )


def seed_capabilities(conn, current):
    capabilities = [
        ("table.read", "读取表格型数据", "feishu-sync", "local-database"),
        ("table.write", "写入表格型数据", "feishu-sync", "local-database"),
        ("table.update", "更新表格型数据", "feishu-sync", "local-database"),
        ("file.upload", "上传文件", "local-file-store", None),
        ("file.download", "下载文件", "local-file-store", None),
        ("message.send", "发送消息通知", "message-notifier", None),
        ("image.describe", "理解图片并生成结构化描述", "model-provider", None),
        ("image.generate", "生成图片", "image-generator", None),
        ("prompt.compose", "组合并增强提示词", "model-provider", None),
        ("text.generate", "生成文案", "model-provider", "text-generator"),
        ("document.parse", "解析PDF和Word文档", "knowledge-base", None),
        ("text.embed", "将文本转换为向量", "knowledge-base", None),
        ("text.rerank", "重新排序知识检索结果", "knowledge-base", None),
        ("knowledge.ingest", "处理知识库文档并建立索引", "knowledge-base", None),
        ("knowledge.search", "检索知识库相关片段", "knowledge-base", None),
        ("chat.generate", "根据知识库生成带来源的回复", "rag-chat", None),
        ("lead.normalize", "清洗并标准化线索", "lead-cleaner", None),
        ("customer.merge", "按客户身份归并客户", "customer-merge", None),
        ("page.generate", "生成商品详情页", "page-generator", None),
        ("mcp.server.manage", "管理 MCP 服务连接", "mcp-bridge", None),
        ("mcp.tools.discover", "发现 MCP 服务提供的工具", "mcp-bridge", None),
        ("mcp.tool.call", "调用 MCP 工具并记录日志", "mcp-bridge", None),
        ("workflow.product_main_image.run", "运行商品主图生成工作流", "product-main-image", None),
        ("workflow.product_main_detail.run", "运行主图详情页生成工作流", "product-main-image", None),
        ("xhs.search", "搜索小红书笔记", "xhs-weekly-report", None),
        ("xhs.comments", "获取小红书笔记评论", "xhs-weekly-report", None),
        ("report.generate", "生成调研周报", "xhs-weekly-report", None),
        ("workflow.xhs_weekly_report.run", "运行小红书周报工作流", "xhs-weekly-report", None),
        ("xhs.link.comments", "按单条小红书链接获取评论", "xhs-weekly-report", None),
        ("xhs.link.analyze", "分析单条小红书链接评论", "xhs-weekly-report", None),
        ("workflow.xhs_link_analysis.run", "运行单条小红书链接分析工作流", "xhs-weekly-report", None),
    ]
    for name, description, provider, fallback in capabilities:
        conn.execute(
            """
            INSERT OR IGNORE INTO capabilities (
                name, description, provider_module_id, fallback_module_id, enabled, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 1, ?, ?)
            """,
            (name, description, provider, fallback, current, current),
        )
        conn.execute(
            """
            UPDATE capabilities
            SET description = ?, provider_module_id = ?, fallback_module_id = ?, updated_at = ?
            WHERE name = ?
            """,
            (description, provider, fallback, current, name),
        )

    conn.execute("DELETE FROM module_configs WHERE module_id = 'xhs-link-analysis'")
    conn.execute("DELETE FROM modules WHERE id = 'xhs-link-analysis'")


def seed_workflows(conn, current):
    definition = {
        "steps": [
            {"capability": "file.upload", "module": "local-file-store"},
            {"capability": "lead.normalize", "module": "lead-cleaner"},
            {"capability": "customer.merge", "module": "customer-merge"},
            {"capability": "table.write", "module": "feishu-sync", "target": "线索明细表"},
            {"capability": "table.write", "module": "feishu-sync", "target": "客户表"},
        ]
    }
    conn.execute(
        """
        INSERT OR IGNORE INTO workflows (
            id, name, description, definition_json, enabled, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 1, ?, ?)
        """,
        (
            "lead-import-to-feishu",
            "CSV 线索清洗与飞书同步",
            "上传 CSV，清洗线索，归并客户，并通过 table.write 能力同步到飞书表格。",
            to_json(definition),
            current,
            current,
        ),
    )
    product_definition = {
        "steps": [
            {"capability": "image.generate", "module": "image-generator"},
            {"capability": "file.upload", "module": "local-file-store", "target": "generated_assets"},
        ]
    }
    conn.execute(
        """
        INSERT OR IGNORE INTO workflows (
            id, name, description, definition_json, enabled, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 1, ?, ?)
        """,
        (
            "product-main-image",
            "商品主图一键生成",
            "创建商品任务，调用 image.generate 能力生成主图，并保存到本地资产库。",
            to_json(product_definition),
            current,
            current,
        ),
    )
    detail_product_definition = {
        "steps": [
            {"capability": "image.describe", "module": "model-provider", "target": "产品图"},
            {"capability": "image.describe", "module": "model-provider", "target": "参考图"},
            {"capability": "prompt.compose", "module": "model-provider", "target": "最终提示词"},
            {"capability": "image.generate", "module": "image-generator", "target": "主图结果"},
            {"capability": "file.upload", "module": "local-file-store", "target": "generated_assets"},
        ]
    }
    conn.execute(
        """
        INSERT OR IGNORE INTO workflows (
            id, name, description, definition_json, enabled, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 1, ?, ?)
        """,
        (
            "product-main-detail",
            "主图详情页生成",
            "读取产品图、参考图和主图提示词，先通过模型反推产品与风格描述，再调用 image.generate 生成主图并回写飞书主图结果字段。",
            to_json(detail_product_definition),
            current,
            current,
        ),
    )
    conn.execute(
        """
        UPDATE workflows
        SET description = ?, definition_json = ?, updated_at = ?
        WHERE id = 'product-main-detail'
        """,
        (
            "读取产品图、参考图和主图提示词，先通过模型反推产品与风格描述，再调用 image.generate 生成主图并回写飞书主图结果字段。",
            to_json(detail_product_definition),
            current,
        ),
    )
    xhs_weekly_definition = {
        "steps": [
            {"capability": "xhs.search", "module": "xhs-weekly-report", "target": "搜索高评论笔记"},
            {"capability": "xhs.comments", "module": "xhs-weekly-report", "target": "抓取笔记评论"},
            {"capability": "text.generate", "module": "model-provider", "target": "单篇评论洞察"},
            {"capability": "table.write", "module": "feishu-sync", "target": "小红书单篇分析明细表"},
            {"capability": "report.generate", "module": "model-provider", "target": "Markdown 周报"},
            {"capability": "file.upload", "module": "local-file-store", "target": "本地周报文件"},
            {"capability": "table.write", "module": "feishu-sync", "target": "小红书周报表"},
        ]
    }
    conn.execute(
        """
        INSERT OR IGNORE INTO workflows (
            id, name, description, definition_json, enabled, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 1, ?, ?)
        """,
        (
            "xhs-weekly-report",
            "小红书消费者洞察",
            "输入关键词，TikHub 负责搜索笔记和抓取评论，模型负责单篇分析和周报总结，并回写飞书 ai 表格和每周更新总结报告。",
            to_json(xhs_weekly_definition),
            current,
            current,
        ),
    )
    conn.execute(
        """
        UPDATE workflows
        SET name = ?, description = ?, definition_json = ?, updated_at = ?
        WHERE id = 'xhs-weekly-report'
        """,
        (
            "小红书消费者洞察",
            "输入关键词，TikHub 负责搜索笔记和抓取评论，模型负责单篇分析和周报总结，并回写飞书 ai 表格和每周更新总结报告。",
            to_json(xhs_weekly_definition),
            current,
        ),
    )
    xhs_link_definition = {
        "steps": [
            {"capability": "table.read", "module": "feishu-sync", "target": "数据表待处理链接"},
            {"capability": "xhs.link.comments", "module": "xhs-weekly-report", "target": "TikHub 抓取评论"},
            {"capability": "text.generate", "module": "model-provider", "target": "DeepSeek 单条链接分析"},
            {"capability": "table.write", "module": "feishu-sync", "target": "输出表"},
            {"capability": "table.update", "module": "feishu-sync", "target": "数据表任务状态"},
        ]
    }
    conn.execute(
        """
        INSERT OR IGNORE INTO workflows (
            id, name, description, definition_json, enabled, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 1, ?, ?)
        """,
        (
            "xhs-link-analysis",
            "单条小红书链接分析",
            "读取飞书数据表中的待处理小红书链接，TikHub 抓取评论，模型分析评论洞察，并写入输出表。",
            to_json(xhs_link_definition),
            current,
            current,
        ),
    )
    conn.execute(
        """
        UPDATE workflows
        SET name = ?, description = ?, definition_json = ?, updated_at = ?
        WHERE id = 'xhs-link-analysis'
        """,
        (
            "单条小红书链接分析",
            "读取飞书数据表中的待处理小红书链接，TikHub 抓取评论，模型分析评论洞察，并写入输出表。",
            to_json(xhs_link_definition),
            current,
        ),
    )
    knowledge_definition = {
        "steps": [
            {"capability": "document.parse", "module": "knowledge-base"},
            {"capability": "text.embed", "module": "knowledge-base"},
            {"capability": "knowledge.ingest", "module": "knowledge-base", "target": "Qdrant"},
        ]
    }
    conn.execute(
        """
        INSERT OR IGNORE INTO workflows (
            id, name, description, definition_json, enabled, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 1, ?, ?)
        """,
        (
            "knowledge-document-ingest",
            "知识库文档处理",
            "解析PDF或Word，切分文字，生成向量并写入Qdrant。",
            to_json(knowledge_definition),
            current,
            current,
        ),
    )
    conn.execute(
        """
        UPDATE workflows
        SET name = ?, description = ?, definition_json = ?, updated_at = ?
        WHERE id = 'knowledge-document-ingest'
        """,
        (
            "知识库文档处理",
            "解析PDF或Word，切分文字，生成向量并写入Qdrant。",
            to_json(knowledge_definition),
            current,
        ),
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO intake_listener_state (
            id, name, workflow_id, enabled, interval_seconds, status, created_at, updated_at
        ) VALUES ('feishu-form-csv', 'CSV 线索导入监听', 'lead-import-to-feishu', 0, 60, 'stopped', ?, ?)
        """,
        (current, current),
    )


def seed_model_profiles(conn: sqlite3.Connection, current: str) -> None:
    existing = conn.execute("SELECT COUNT(*) AS count FROM model_profiles").fetchone()
    if existing and existing["count"]:
        return

    legacy = {
        item["key"]: item["value"]
        for item in conn.execute(
            "SELECT key, value FROM module_configs WHERE module_id = 'model-provider'"
        ).fetchall()
    }
    if not any((legacy.get("apiKey"), legacy.get("baseUrl"), legacy.get("model"))):
        return

    base_url = legacy.get("baseUrl", "")
    model = legacy.get("model", "")
    name = "硅基流动" if "siliconflow" in base_url.lower() else "默认模型"
    if model:
        name = f"{name} {model}"

    conn.execute(
        """
        INSERT INTO model_profiles (
            id, name, purpose, base_url, api_key, model, auth_mode, provider_mode,
            enabled, is_default, created_at, updated_at
        ) VALUES (?, ?, 'default', ?, ?, ?, ?, ?, 1, 1, ?, ?)
        """,
        (
            stable_id("model", f"{base_url}:{model}"),
            name,
            base_url,
            legacy.get("apiKey", ""),
            model,
            legacy.get("authMode", "bearer"),
            legacy.get("providerMode", "chat"),
            current,
            current,
        ),
    )
