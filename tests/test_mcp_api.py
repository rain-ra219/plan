from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.routers import mcp as mcp_router


def test_mcp_discovery_persists_protocol_metadata_and_masks_token(monkeypatch, temp_db):
    client = TestClient(app)
    monkeypatch.setattr(
        mcp_router,
        "discover_tools",
        lambda endpoint_url, auth_token="": {
            "protocol_version": "2026-07-28",
            "protocol_mode": "modern",
            "server_info": {"name": "ERP MCP", "version": "2.0"},
            "capabilities": {"tools": {}},
            "instructions": "只读ERP查询",
            "tools": [
                {
                    "name": "get_order",
                    "description": "查询订单",
                    "inputSchema": {"type": "object"},
                }
            ],
            "ttl_ms": 300000,
            "cache_scope": "private",
        },
    )

    created = client.post(
        "/api/mcp/servers",
        json={
            "name": "ERP",
            "endpoint_url": "https://erp.example.com/mcp",
            "auth_type": "bearer",
            "auth_token": "mcp-secret",
        },
    )
    assert created.status_code == 200
    server_id = created.json()["id"]
    assert created.json()["has_auth_token"] is True
    assert "auth_token" not in created.json()

    discovered = client.post(f"/api/mcp/servers/{server_id}/discover")

    assert discovered.status_code == 200
    assert discovered.json()["protocol_version"] == "2026-07-28"
    assert discovered.json()["protocol_mode"] == "modern"
    assert discovered.json()["server_info"]["name"] == "ERP MCP"
    assert discovered.json()["tools"][0]["name"] == "get_order"


def test_mcp_mapping_can_explicitly_authorize_read_only_chat_use(monkeypatch, temp_db):
    client = TestClient(app)
    created = client.post(
        "/api/mcp/servers",
        json={"name": "ERP", "endpoint_url": "https://erp.example.com/mcp"},
    ).json()

    mapping = client.post(
        "/api/mcp/mappings",
        json={
            "server_id": created["id"],
            "tool_name": "get_order",
            "capability": "erp.order.read",
            "enabled": True,
            "chat_enabled": True,
            "read_only": True,
        },
    )

    assert mapping.status_code == 200
    assert mapping.json()["chat_enabled"] is True
    assert mapping.json()["read_only"] is True
