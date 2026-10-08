"""Configure the public-data demo using application services inside the backend container.

Run with PYTHONPATH=/app and --knowledge-dir pointing at the nine public TXT files.
Only the named public-data connection and knowledge base are created/reused.
Ingestion uses the application's normal persistent queue and configured embedding model.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.database import get_conn
from app.routers.mcp import (
    McpMappingRequest,
    McpServerRequest,
    create_mcp_server,
    discover_mcp_server,
    upsert_mcp_mapping,
)
from tools.knowledge_base.service import create_knowledge_base, save_document


def configure(knowledge_dir: Path) -> dict:
    files = sorted(knowledge_dir.glob("*.txt"))
    if len(files) != 9:
        raise ValueError("Expected the nine public historical data explanation files")
    # Validate files before making any configuration changes.
    documents = [(path.name, path.read_bytes()) for path in files]
    if any(not data or len(data) > 100_000 for _, data in documents):
        raise ValueError("Public knowledge files must be nonempty and smaller than 100 KB")

    endpoint = "http://public-retail:18011/mcp"
    with get_conn() as conn:
        existing = conn.execute("SELECT id, enabled FROM mcp_servers WHERE endpoint_url=?", (endpoint,)).fetchall()
    if len(existing) > 1:
        raise ValueError("Duplicate public-data connections exist; select one in MCP management first")
    if existing and not existing[0]["enabled"]:
        raise ValueError("The existing public-data connection is disabled; enable it explicitly in MCP management")
    server_id = existing[0]["id"] if existing else create_mcp_server(McpServerRequest(
        name="公开历史交易 · UCI Online Retail", endpoint_url=endpoint,
    ))["id"]
    discovery = discover_mcp_server(server_id)
    expected_tools = {"get_dataset_info", "get_invoice", "get_customer_summary", "summarize_period"}
    if {tool["name"] for tool in discovery["tools"]} != expected_tools:
        raise ValueError("The public-data connection did not discover the expected four tools")
    for name in sorted(expected_tools):
        upsert_mcp_mapping(McpMappingRequest(
            server_id=server_id, tool_name=name, capability=f"public_retail.{name}",
            enabled=True, chat_enabled=True, read_only=True, allowed_roles=["admin"],
        ))

    with get_conn() as conn:
        bases = conn.execute("SELECT id FROM knowledge_bases WHERE name=?", ("公开历史交易数据说明",)).fetchall()
        if len(bases) > 1:
            raise ValueError("Duplicate public-data knowledge bases exist; resolve the name before retrying")
        kb_id = bases[0]["id"] if bases else create_knowledge_base(
            conn, "公开历史交易数据说明",
            "UCI Online Retail 2010—2011 年真实公开历史交易的来源、字段和统计口径。项目编写的解释材料，不是商家原始制度。",
        )["id"]
        saved = [save_document(conn, kb_id, name, "text/plain", data) for name, data in documents]
    return {"server_id": server_id, "endpoint": endpoint, "tool_count": len(expected_tools),
            "allowed_roles": ["admin"], "knowledge_base_id": kb_id,
            "documents": [{"filename": item["filename"], "status": item["status"], "created": item["created"]} for item in saved]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--knowledge-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(configure(args.knowledge_dir), ensure_ascii=False, indent=2))
