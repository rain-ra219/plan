from __future__ import annotations

import io
import json
import urllib.error

from app import mcp_client


class FakeResponse:
    def __init__(self, payload: dict):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, *args) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def request_payload(request) -> dict:
    return json.loads(request.data.decode("utf-8"))


def test_modern_discovery_uses_stateless_metadata_and_headers(monkeypatch):
    requests = []

    def fake_urlopen(request, timeout):
        requests.append(request)
        payload = request_payload(request)
        if payload["method"] == "server/discover":
            return FakeResponse(
                {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "resultType": "complete",
                        "supportedVersions": [mcp_client.MCP_PROTOCOL_VERSION],
                        "capabilities": {"tools": {}},
                        "_meta": {
                            "io.modelcontextprotocol/serverInfo": {
                                "name": "ERP MCP",
                                "version": "2.0.0",
                            }
                        },
                    },
                }
            )
        return FakeResponse(
            {
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": {
                    "resultType": "complete",
                    "tools": [
                        {
                            "name": "get_order",
                            "description": "查询订单",
                            "inputSchema": {"type": "object"},
                        }
                    ],
                    "ttlMs": 300000,
                    "cacheScope": "private",
                },
            }
        )

    monkeypatch.setattr(mcp_client.urllib.request, "urlopen", fake_urlopen)

    result = mcp_client.discover_tools("https://erp.example.com/mcp", auth_token="secret")

    assert result["protocol_mode"] == "modern"
    assert result["protocol_version"] == mcp_client.MCP_PROTOCOL_VERSION
    assert result["server_info"]["name"] == "ERP MCP"
    assert result["tools"][0]["name"] == "get_order"
    assert [request_payload(item)["method"] for item in requests] == ["server/discover", "tools/list"]
    assert request_payload(requests[0])["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] == mcp_client.MCP_PROTOCOL_VERSION
    assert requests[0].headers["Mcp-method"] == "server/discover"
    assert requests[1].headers["Mcp-protocol-version"] == mcp_client.MCP_PROTOCOL_VERSION
    assert requests[1].headers["Authorization"] == "Bearer secret"


def test_discovery_falls_back_to_legacy_initialize(monkeypatch):
    methods = []

    def fake_urlopen(request, timeout):
        payload = request_payload(request)
        methods.append(payload["method"])
        if payload["method"] == "notifications/initialized":
            return FakeResponse({})
        if payload["method"] == "server/discover":
            body = io.BytesIO(json.dumps({"error": {"code": -32601, "message": "Method not found"}}).encode("utf-8"))
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, body)
        if payload["method"] == "initialize":
            return FakeResponse(
                {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "protocolVersion": mcp_client.LEGACY_PROTOCOL_VERSION,
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "Legacy MCP", "version": "1.0"},
                    },
                }
            )
        return FakeResponse(
            {
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": {"tools": [{"name": "legacy_lookup", "inputSchema": {"type": "object"}}]},
            }
        )

    monkeypatch.setattr(mcp_client.urllib.request, "urlopen", fake_urlopen)

    result = mcp_client.discover_tools("https://legacy.example.com/mcp")

    assert result["protocol_mode"] == "legacy"
    assert result["protocol_version"] == mcp_client.LEGACY_PROTOCOL_VERSION
    assert result["server_info"]["name"] == "Legacy MCP"
    assert methods == ["server/discover", "initialize", "notifications/initialized", "tools/list"]


def test_modern_tool_call_preserves_input_required_result(monkeypatch):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        payload = request_payload(request)
        return FakeResponse(
            {
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": {
                    "resultType": "input_required",
                    "inputRequests": {
                        "order_number": {
                            "method": "elicitation/create",
                            "params": {"message": "请提供订单号"},
                        }
                    },
                    "requestState": "state-1",
                },
            }
        )

    monkeypatch.setattr(mcp_client.urllib.request, "urlopen", fake_urlopen)

    result = mcp_client.call_tool(
        "https://erp.example.com/mcp",
        "get_order",
        {"customer": "张三"},
        protocol_version=mcp_client.MCP_PROTOCOL_VERSION,
        protocol_mode="modern",
    )

    payload = request_payload(captured["request"])
    assert result["resultType"] == "input_required"
    assert result["requestState"] == "state-1"
    assert payload["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] == mcp_client.MCP_PROTOCOL_VERSION
    assert captured["request"].headers["Mcp-name"] == "get_order"
