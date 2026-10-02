"""Local disposable UI demo. All answers/ERP facts are synthetic, no model API.

Run from the project root. Never points at the working database or .env file.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import database as db  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.main import app  # noqa: E402
from tools.rag_chat import service as chat, mcp_tools  # noqa: E402
from tools.knowledge_base.service import create_knowledge_base  # noqa: E402


def main():
    import uvicorn

    with tempfile.TemporaryDirectory(prefix="plan-synthetic-ui-") as root:
        db.DATA_DIR = Path(root) / "data"
        db.STORAGE_DIR = Path(root) / "storage"
        db.UPLOAD_DIR = db.STORAGE_DIR / "uploads"
        db.DB_PATH = db.DATA_DIR / "platform.db"
        os.environ.update(APP_LOGIN_USERNAME="demo_admin", APP_LOGIN_PASSWORD_HASH=hash_password("Demo12345!"),
                          APP_SESSION_SECRET=secrets.token_urlsafe(32), APP_COOKIE_SECURE="false", ALLOW_LOCAL_NO_AUTH="false")
        os.environ.pop("ADMIN_TOKEN", None)
        db.init_db()
        with db.get_conn() as conn:
            kb = create_knowledge_base(conn, "合成演示 · 售后制度", "离线回放，不代表真实模型效果")
            now = db.now_iso()
            conn.execute("""INSERT INTO model_profiles
                (id,name,purpose,base_url,api_key,model,auth_mode,provider_mode,enabled,is_default,created_at,updated_at)
                VALUES ('synthetic','合成回放（无模型调用）','text','http://unused','synthetic','offline-fixture','bearer','chat',1,1,?,?)""", (now, now))
            schema = [{"name": "get_customer_profile", "title": "模拟客户查询", "description": "查询合成客户资料", "inputSchema": {"type": "object", "properties": {"customer_name": {"type": "string", "title": "客户姓名"}}, "required": ["customer_name"]}}]
            conn.execute("""INSERT INTO mcp_servers
                (id,name,transport,endpoint_url,enabled,status,tools_json,protocol_version,protocol_mode,created_at,updated_at)
                VALUES ('demo_erp','合成 ERP','http','http://unused',1,'healthy',?,'2026-07-28','modern',?,?)""", (json.dumps(schema, ensure_ascii=False), now, now))
            conn.execute("""INSERT INTO mcp_tool_mappings
                (server_id,tool_name,capability,enabled,chat_enabled,read_only,created_at,updated_at)
                VALUES ('demo_erp','get_customer_profile','customer.read',1,1,1,?,?)""", (now, now))

        def fixture_model(prompt, config, system):
            if system == mcp_tools.ROUTER_SYSTEM:
                question = prompt.split("本次问题：", 1)[-1].split("\n", 1)[0]
                if "客户" in question or "订单" in question:
                    arguments = {"customer_name": "张三"} if "张三" in question else {}
                    return json.dumps({"serverId": "demo_erp", "toolName": "get_customer_profile", "arguments": arguments}, ensure_ascii=False)
                return '{"toolName":"","arguments":{}}'
            return "**合成演示回答**：标准商品签收后 **7 天**内可申请退货。[1]\n\n| 条件 | 要求 |\n| --- | --- |\n| 商品 | 未使用 |\n| 包装 | 完整 |\n\n这段回答由固定回放生成，用于验证界面和流程。"

        chat.generate_text = fixture_model
        chat.search_knowledge = lambda *a, **kw: [{"knowledge_base_id": kb["id"], "document_id": "synthetic_doc", "chunk_index": 0, "filename": "合成售后制度.txt", "page": 1, "text": "标准商品签收后 7 天内可申请退货，必须未使用且包装完整。", "rerank_score": .9}]
        chat.search_knowledge_bases = chat.search_knowledge
        mcp_tools.call_tool = lambda *a, **kw: {"structuredContent": {"isDemo": True, "customer": "张三", "asOfDate": "2026-07-30", "signedAt": "2026-07-26"}}

        @asynccontextmanager
        async def lifespan(_):
            yield

        app.router.lifespan_context = lifespan
        print("Synthetic demo: http://127.0.0.1:18000 ; user demo_admin / Demo12345! ; no external calls")
        uvicorn.run(app, host="127.0.0.1", port=18000)


if __name__ == "__main__":
    main()
