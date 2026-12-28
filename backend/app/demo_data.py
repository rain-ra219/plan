from __future__ import annotations

import argparse
import json
import secrets
from datetime import datetime, timedelta
from typing import Any

from . import database
from .auth import BOOTSTRAP_ADMIN_ID, ensure_auth_schema, hash_password
from .database import BEIJING_TZ


DEMO_PREFIX = "demo_"


def seed_demo_data(conn: Any) -> dict[str, int]:
    """Add deterministic interview data without calling external services."""
    from app.routers.users import ensure_user_knowledge_access_schema
    from tools.rag_chat.schema import ensure_schema as ensure_chat_schema

    ensure_auth_schema(conn)
    ensure_user_knowledge_access_schema(conn)
    ensure_chat_schema(conn)

    _seed_knowledge_bases(conn)
    _seed_demo_users(conn)
    _seed_chat_history(conn)
    _seed_customers_and_leads(conn)
    _seed_product_tasks(conn)
    _seed_workflow_history(conn)

    return demo_counts(conn)


def clear_demo_data(conn: Any) -> dict[str, int]:
    """Remove only rows owned by this demo seed."""
    tables_and_columns = [
        ("chat_messages", "id"),
        ("chat_sessions", "id"),
        ("user_knowledge_base_access", "user_id"),
        ("users", "id"),
        ("knowledge_documents", "id"),
        ("knowledge_bases", "id"),
        ("task_logs", "task_id"),
        ("task_queue", "id"),
        ("workflow_runs", "id"),
        ("leads", "id"),
        ("customers", "id"),
        ("product_tasks", "id"),
    ]
    for table, column in tables_and_columns:
        if _table_exists(conn, table):
            conn.execute(f"DELETE FROM {table} WHERE {column} LIKE ?", (f"{DEMO_PREFIX}%",))
    return demo_counts(conn)


def demo_counts(conn: Any) -> dict[str, int]:
    targets = {
        "knowledge_bases": "id",
        "users": "id",
        "chat_sessions": "id",
        "workflow_runs": "id",
        "task_queue": "id",
        "leads": "id",
        "customers": "id",
        "product_tasks": "id",
    }
    return {
        table: int(
            conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} LIKE ?", (f"{DEMO_PREFIX}%",)).fetchone()[0]
        )
        if _table_exists(conn, table)
        else 0
        for table, column in targets.items()
    }


def _seed_knowledge_bases(conn: Any) -> None:
    current = _at(1)
    rows = [
        ("demo_kb_product", "产品与品牌资料库", "产品卖点、品牌定位与标准介绍，供售前和内容团队查询。", "demo_product_knowledge"),
        ("demo_kb_operations", "电商运营 SOP", "覆盖询价处理、订单跟进、异常升级和跨部门协作流程。", "demo_operations_knowledge"),
        ("demo_kb_service", "客服常见问题", "收录交期、定制、售后与物流等高频问题的统一口径。", "demo_service_knowledge"),
    ]
    conn.executemany(
        """
        INSERT INTO knowledge_bases (id, name, description, vector_collection, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, 'ready', ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            description = excluded.description,
            updated_at = excluded.updated_at
        """,
        [(*row, current, current) for row in rows],
    )


def _seed_demo_users(conn: Any) -> None:
    current = _at(1)
    for user_id, username in (("demo_user_sales", "demo_sales"), ("demo_user_ops", "demo_ops")):
        conn.execute(
            """
            INSERT OR IGNORE INTO users (
                id, username, password_hash, role, enabled, avatar, created_at, updated_at
            ) VALUES (?, ?, ?, 'user', 1, '', ?, ?)
            """,
            (user_id, username, hash_password(secrets.token_urlsafe(32)), current, current),
        )
    access = [
        ("demo_user_sales", "demo_kb_product", current),
        ("demo_user_sales", "demo_kb_service", current),
        ("demo_user_ops", "demo_kb_operations", current),
        ("demo_user_ops", "demo_kb_service", current),
    ]
    conn.executemany(
        "INSERT OR IGNORE INTO user_knowledge_base_access (user_id, knowledge_base_id, created_at) VALUES (?, ?, ?)",
        access,
    )


def _seed_chat_history(conn: Any) -> None:
    sessions = [
        ("demo_chat_sales", "demo_kb_product", "定制订单与交期说明", 50),
        ("demo_chat_ops", "demo_kb_operations", "高意向询盘处理流程", 35),
    ]
    for session_id, knowledge_base_id, title, minutes in sessions:
        created = _at(minutes)
        conn.execute(
            """
            INSERT INTO chat_sessions (id, user_id, knowledge_base_id, title, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET title = excluded.title, updated_at = excluded.updated_at
            """,
            (session_id, BOOTSTRAP_ADMIN_ID, knowledge_base_id, title, created, created),
        )

    messages = [
        ("demo_message_sales_q", "demo_chat_sales", "user", "客户询问 500 件定制包装的交期，应该怎么回复？", [], 49),
        (
            "demo_message_sales_a",
            "demo_chat_sales",
            "assistant",
            "建议先确认包装工艺和最终设计稿。常规定制订单在设计稿确认后 12—15 个工作日完成；如需打样，需额外预留 3—5 个工作日。回复时应同时说明数量、交付城市和期望日期会影响最终排期。",
            [
                {"filename": "产品交付说明.docx", "page": 3, "text": "定制订单从设计稿确认之日起进入生产排期。"},
                {"filename": "客服标准话术.pdf", "page": 8, "text": "交期答复需说明影响排期的前置条件。"},
            ],
            48,
        ),
        ("demo_message_ops_q", "demo_chat_ops", "user", "收到高意向询盘后，自动化流程会做什么？", [], 34),
        (
            "demo_message_ops_a",
            "demo_chat_ops",
            "assistant",
            "系统会先标准化客户名称、联系方式、产品和数量，再按客户身份合并历史询盘；随后写入飞书线索表与客户表，并在关键字段缺失或同步失败时保留本地记录和错误日志，便于人工补充后继续处理。",
            [
                {"filename": "询盘处理 SOP.docx", "page": 2, "text": "新询盘依次经过字段清洗、客户归并和业务表同步。"},
                {"filename": "异常处理规范.pdf", "page": 4, "text": "外部回写失败时不得丢弃已经标准化的数据。"},
            ],
            33,
        ),
    ]
    for message_id, session_id, role, content, sources, minutes in messages:
        created = _at(minutes)
        conn.execute(
            """
            INSERT INTO chat_messages (
                id, session_id, user_id, role, content, sources_json, created_at,
                model_profile_id, model_profile_name, model_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, '', '演示回答', 'demo-rag')
            ON CONFLICT(id) DO UPDATE SET content = excluded.content, sources_json = excluded.sources_json
            """,
            (message_id, session_id, BOOTSTRAP_ADMIN_ID, role, content, _json(sources), created),
        )


def _seed_customers_and_leads(conn: Any) -> None:
    customers = [
        ("demo_customer_01", "星屿家居", "林女士", "杭州", "demo-lin@example.com", "阿里国际站", 3, 1, "重点跟进", "连续询问材质、打样和交期，采购意向明确。"),
        ("demo_customer_02", "North Peak Studio", "Emma", "新加坡", "demo-emma@example.com", "独立站", 2, 0, "已报价", "关注小批量定制，已发送阶梯报价。"),
        ("demo_customer_03", "木棉生活馆", "周先生", "广州", "demo-zhou@example.com", "飞书表单", 2, 1, "待补充", "需要确认包装尺寸与收货时间。"),
        ("demo_customer_04", "日光选物", "陈女士", "成都", "demo-chen@example.com", "小红书", 1, 0, "培育中", "对新品组合感兴趣，暂未确认采购数量。"),
    ]
    for index, row in enumerate(customers):
        created = _at(180 - index * 12)
        conn.execute(
            """
            INSERT INTO customers (
                id, customer_name, contact_person, region, contact, source_platform,
                lead_count, pending_count, latest_inquiry_time, latest_raw_content,
                customer_status, key_reason, summary, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                lead_count = excluded.lead_count,
                pending_count = excluded.pending_count,
                customer_status = excluded.customer_status,
                summary = excluded.summary,
                updated_at = excluded.updated_at
            """,
            (*row[:8], created, row[9], row[8], row[9], row[9], created, created),
        )

    leads = [
        ("demo_lead_01", "demo_customer_01", "星屿家居", "林女士", "阿里国际站", "香薰礼盒", "500 套", "定制 LOGO，询问打样与交期", "高", "无", "已整理打样费与量产交期，建议当天完成报价。", "已跟进"),
        ("demo_lead_02", "demo_customer_02", "North Peak Studio", "Emma", "独立站", "陶瓷杯礼盒", "200 套", "需要英文包装与条码", "高", "目标到货日期", "先确认到货日期，再给出海运与空运两个方案。", "已报价"),
        ("demo_lead_03", "demo_customer_03", "木棉生活馆", "周先生", "飞书表单", "节日伴手礼", "300 套", "希望组合三款产品", "中", "包装尺寸", "发送现有组合规格，并请客户确认预算区间。", "待处理"),
        ("demo_lead_04", "demo_customer_04", "日光选物", "陈女士", "小红书", "桌面香氛", "待确认", "咨询新品和起订量", "中", "数量、城市", "介绍起订量并追问预计数量和收货城市。", "培育中"),
        ("demo_lead_05", "demo_customer_01", "星屿家居", "林女士", "阿里国际站", "补充装", "1000 件", "询问长期采购价格", "高", "年度频次", "提供季度采购阶梯价，并确认年度采购频次。", "已跟进"),
        ("demo_lead_06", "demo_customer_03", "木棉生活馆", "周先生", "飞书表单", "手提袋", "300 个", "需要与礼盒统一视觉", "中", "设计源文件", "请客户提供源文件，设计团队可先给出排版建议。", "待处理"),
    ]
    for index, row in enumerate(leads):
        lead_id, customer_id, customer_name, contact_person, platform, product, quantity, demand, intent, missing, reply, status = row
        created = _at(150 - index * 11)
        conn.execute(
            """
            INSERT INTO leads (
                id, lead_key, source_platform, inquiry_time, customer_name, contact_person,
                region, contact, product_title, raw_content, product, quantity, demand,
                missing_info, intent_level, suggested_reply, customer_id, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, '', '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                intent_level = excluded.intent_level,
                suggested_reply = excluded.suggested_reply,
                status = excluded.status,
                updated_at = excluded.updated_at
            """,
            (
                lead_id,
                f"demo:{lead_id}",
                platform,
                created,
                customer_name,
                contact_person,
                product,
                demand,
                product,
                quantity,
                demand,
                missing,
                intent,
                reply,
                customer_id,
                status,
                created,
                created,
            ),
        )


def _seed_product_tasks(conn: Any) -> None:
    rows = [
        ("demo_product_01", "极简香薰礼盒", "家居香氛", "已完成", "待处理", "已完成", "商业棚拍风格，米白背景，柔和侧光"),
        ("demo_product_02", "旅行茶具套装", "生活方式", "已完成", "已完成", "已完成", "自然木质桌面，东方生活方式场景"),
        ("demo_product_03", "陶瓷马克杯", "办公礼赠", "生成中", "待处理", "待处理", "纯色背景，突出釉面质感和杯型"),
    ]
    for index, row in enumerate(rows):
        task_id, name, category, main_status, detail_status, copy_status, prompt = row
        current = _at(90 - index * 14)
        conn.execute(
            """
            INSERT INTO product_tasks (
                id, product_name, product_category, prompt, main_image_ratio, detail_page_ratio,
                main_image_status, detail_page_status, copy_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, '1:1', '3:4', ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                main_image_status = excluded.main_image_status,
                detail_page_status = excluded.detail_page_status,
                copy_status = excluded.copy_status,
                updated_at = excluded.updated_at
            """,
            (task_id, name, category, prompt, main_status, detail_status, copy_status, current, current),
        )


def _seed_workflow_history(conn: Any) -> None:
    specs = [
        ("demo_run_01", "lead-import-to-feishu", "success", 46, 2840, "导入 18 条询盘，归并 12 位客户"),
        ("demo_run_02", "xhs-link-analysis", "success", 39, 18320, "完成 1 篇笔记与 126 条评论分析"),
        ("demo_run_03", "product-main-image", "success", 31, 27400, "主图生成并完成飞书回写"),
        ("demo_run_04", "knowledge-document-ingest", "success", 24, 6120, "文档切分为 34 个知识片段"),
        ("demo_run_05", "xhs-weekly-report", "partial_success", 18, 42600, "完成 20 篇分析，本地报告已保留"),
        ("demo_run_06", "product-main-detail", "success", 12, 31800, "完成产品理解、提示词组合与主图生成"),
        ("demo_run_07", "lead-import-to-feishu", "failed", 7, 940, "字段校验失败，未写入外部表格"),
    ]
    for index, (run_id, workflow_id, status, minutes, duration, output) in enumerate(specs):
        # Keep dashboard examples on the current Beijing calendar day.
        now = datetime.now(BEIJING_TZ)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        start = max(midnight, now - timedelta(minutes=minutes))
        started = start.isoformat(timespec="seconds")
        ended = min(now, start + timedelta(milliseconds=duration)).isoformat(timespec="seconds")
        error = "演示：上传文件缺少联系方式字段" if status == "failed" else None
        conn.execute(
            """
            INSERT INTO workflow_runs (
                id, workflow_id, status, input_summary, output_summary, started_at,
                ended_at, duration_ms, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                status = excluded.status,
                output_summary = excluded.output_summary,
                started_at = excluded.started_at,
                ended_at = excluded.ended_at,
                duration_ms = excluded.duration_ms,
                error_message = excluded.error_message
            """,
            (
                run_id,
                workflow_id,
                status,
                _json({"source": "面试演示数据", "demo": True}),
                _json({"summary": output, "demo": True}),
                started,
                ended,
                duration,
                error,
            ),
        )
        module_id, capability = _workflow_step(workflow_id)
        conn.execute("DELETE FROM task_logs WHERE task_id = ?", (f"demo_task_{index + 1:02d}",))
        conn.execute(
            """
            INSERT INTO task_logs (
                task_id, workflow_id, workflow_run_id, module_id, capability,
                input_summary, output_summary, started_at, ended_at, duration_ms,
                status, error_message, retry_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"demo_task_{index + 1:02d}",
                workflow_id,
                run_id,
                module_id,
                capability,
                _json({"demo": True}),
                _json({"summary": output}),
                started,
                ended,
                duration,
                status,
                error,
                0,
            ),
        )
        conn.execute(
            """
            INSERT INTO task_queue (
                id, source, source_key, workflow_id, payload_json, output_summary,
                workflow_run_id, status, priority, attempt_count, max_attempts,
                started_at, ended_at, error_message, created_at, updated_at
            ) VALUES (?, 'demo', ?, ?, ?, ?, ?, ?, 100, 1, 1, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                output_summary = excluded.output_summary,
                workflow_run_id = excluded.workflow_run_id,
                status = excluded.status,
                started_at = excluded.started_at,
                ended_at = excluded.ended_at,
                error_message = excluded.error_message,
                updated_at = excluded.updated_at
            """,
            (
                f"demo_queue_{index + 1:02d}",
                f"demo:queue:{index + 1:02d}",
                workflow_id,
                _json({"demo": True}),
                _json({"summary": output}),
                run_id,
                status,
                started,
                ended,
                error,
                started,
                started,
            ),
        )


def _workflow_step(workflow_id: str) -> tuple[str, str]:
    return {
        "lead-import-to-feishu": ("lead-cleaner", "lead.normalize"),
        "xhs-link-analysis": ("xhs-weekly-report", "xhs.link.analyze"),
        "product-main-image": ("image-generator", "image.generate"),
        "knowledge-document-ingest": ("knowledge-base", "knowledge.ingest"),
        "xhs-weekly-report": ("xhs-weekly-report", "report.generate"),
        "product-main-detail": ("model-provider", "prompt.compose"),
    }[workflow_id]


def _at(minutes_ago: int, duration_ms: int = 0) -> str:
    value = datetime.now(BEIJING_TZ) - timedelta(minutes=minutes_ago) + timedelta(milliseconds=duration_ms)
    return value.isoformat(timespec="seconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _table_exists(conn: Any, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone() is not None


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage clearly labelled interview demo data.")
    parser.add_argument("action", choices=("seed", "clear", "status"), nargs="?", default="seed")
    args = parser.parse_args()

    database.init_db()
    with database.get_conn() as conn:
        if args.action == "seed":
            counts = seed_demo_data(conn)
        elif args.action == "clear":
            counts = clear_demo_data(conn)
        else:
            counts = demo_counts(conn)
    print(json.dumps({"action": args.action, "demo": counts}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
