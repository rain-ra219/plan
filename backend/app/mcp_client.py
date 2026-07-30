from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid
from typing import Any


MCP_PROTOCOL_VERSION = "2026-07-28"
LEGACY_PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "plan-ai-console", "version": "0.2.0"}


class McpClientError(RuntimeError):
    def __init__(self, message: str, *, http_status: int | None = None, rpc_code: int | None = None) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.rpc_code = rpc_code


def discover_tools(endpoint_url: str, timeout: int = 10, auth_token: str = "") -> dict[str, Any]:
    connection = discover_server(endpoint_url, timeout=timeout, auth_token=auth_token)
    result = call_json_rpc(
        endpoint_url,
        "tools/list",
        {},
        timeout=timeout,
        protocol_version=connection["protocol_version"],
        protocol_mode=connection["protocol_mode"],
        auth_token=auth_token,
    )
    tools = result.get("tools", []) if isinstance(result, dict) else []
    if not isinstance(tools, list):
        raise McpClientError("MCP tools/list 返回格式不正确")
    return {
        **connection,
        "tools": [tool for tool in tools if isinstance(tool, dict)],
        "ttl_ms": result.get("ttlMs") if isinstance(result, dict) else None,
        "cache_scope": result.get("cacheScope") if isinstance(result, dict) else None,
    }


def discover_server(endpoint_url: str, timeout: int = 10, auth_token: str = "") -> dict[str, Any]:
    try:
        result = call_json_rpc(
            endpoint_url,
            "server/discover",
            {},
            timeout=timeout,
            protocol_version=MCP_PROTOCOL_VERSION,
            protocol_mode="modern",
            auth_token=auth_token,
        )
        supported = result.get("supportedVersions", []) if isinstance(result, dict) else []
        if supported and MCP_PROTOCOL_VERSION not in supported:
            raise McpClientError(f"MCP 服务不支持协议 {MCP_PROTOCOL_VERSION}")
        meta = result.get("_meta", {}) if isinstance(result, dict) else {}
        return {
            "protocol_version": MCP_PROTOCOL_VERSION,
            "protocol_mode": "modern",
            "server_info": meta.get("io.modelcontextprotocol/serverInfo", {}),
            "capabilities": result.get("capabilities", {}),
            "instructions": result.get("instructions", ""),
        }
    except McpClientError as exc:
        if not _can_fallback_to_legacy(exc):
            raise

    result = initialize(endpoint_url, timeout=timeout, auth_token=auth_token)
    return {
        "protocol_version": str(result.get("protocolVersion") or LEGACY_PROTOCOL_VERSION),
        "protocol_mode": "legacy",
        "server_info": result.get("serverInfo", {}),
        "capabilities": result.get("capabilities", {}),
        "instructions": result.get("instructions", ""),
    }


def call_tool(
    endpoint_url: str,
    tool_name: str,
    arguments: dict[str, Any],
    timeout: int = 30,
    *,
    protocol_version: str = "",
    protocol_mode: str = "",
    auth_token: str = "",
    input_responses: dict[str, Any] | None = None,
    request_state: Any = None,
) -> dict[str, Any]:
    if not protocol_version or protocol_mode not in {"modern", "legacy"}:
        connection = discover_server(endpoint_url, timeout=min(timeout, 10), auth_token=auth_token)
        protocol_version = connection["protocol_version"]
        protocol_mode = connection["protocol_mode"]
    elif protocol_mode == "legacy":
        initialize(endpoint_url, timeout=min(timeout, 10), auth_token=auth_token)

    params: dict[str, Any] = {"name": tool_name, "arguments": arguments}
    if input_responses:
        params["inputResponses"] = input_responses
    if request_state is not None:
        params["requestState"] = request_state
    result = call_json_rpc(
        endpoint_url,
        "tools/call",
        params,
        timeout=timeout,
        protocol_version=protocol_version,
        protocol_mode=protocol_mode,
        auth_token=auth_token,
    )
    return result if isinstance(result, dict) else {"resultType": "complete", "result": result}


def initialize(endpoint_url: str, timeout: int = 10, auth_token: str = "") -> dict[str, Any]:
    result = call_json_rpc(
        endpoint_url,
        "initialize",
        {
            "protocolVersion": LEGACY_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": CLIENT_INFO,
        },
        timeout=timeout,
        protocol_version=LEGACY_PROTOCOL_VERSION,
        protocol_mode="legacy",
        auth_token=auth_token,
        include_protocol_header=False,
    )
    return result if isinstance(result, dict) else {}


def call_json_rpc(
    endpoint_url: str,
    method: str,
    params: dict[str, Any],
    timeout: int = 10,
    *,
    protocol_version: str = "",
    protocol_mode: str = "legacy",
    auth_token: str = "",
    include_protocol_header: bool = True,
) -> Any:
    request_params = dict(params)
    if protocol_mode == "modern":
        request_params["_meta"] = {
            "io.modelcontextprotocol/protocolVersion": protocol_version or MCP_PROTOCOL_VERSION,
            "io.modelcontextprotocol/clientInfo": CLIENT_INFO,
            "io.modelcontextprotocol/clientCapabilities": {},
        }
    payload = {
        "jsonrpc": "2.0",
        "id": f"mcp_{uuid.uuid4().hex[:12]}",
        "method": method,
        "params": request_params,
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if include_protocol_header and protocol_version:
        headers["MCP-Protocol-Version"] = protocol_version
    if protocol_mode == "modern":
        headers["Mcp-Method"] = method
        name = request_params.get("name") or request_params.get("uri")
        if name:
            headers["Mcp-Name"] = str(name)
    if auth_token.strip():
        token = auth_token.strip()
        headers["Authorization"] = token if token.lower().startswith("bearer ") else f"Bearer {token}"

    request = urllib.request.Request(
        endpoint_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        rpc_code, message = _rpc_error(body)
        raise McpClientError(
            message or f"MCP HTTP {exc.code}: {body[:500]}",
            http_status=exc.code,
            rpc_code=rpc_code,
        ) from exc
    except urllib.error.URLError as exc:
        raise McpClientError(f"MCP 连接失败：{exc.reason}") from exc
    except TimeoutError as exc:
        raise McpClientError("MCP 请求超时") from exc

    if not raw.strip():
        return {}
    data = parse_mcp_response(raw)
    if isinstance(data, list):
        data = data[-1] if data else {}
    if not isinstance(data, dict):
        raise McpClientError("MCP 返回不是 JSON-RPC 对象")
    if data.get("error"):
        error = data["error"]
        rpc_code = error.get("code") if isinstance(error, dict) else None
        message = error.get("message") if isinstance(error, dict) else str(error)
        raise McpClientError(message or "MCP 调用失败", rpc_code=rpc_code)
    return data.get("result", {})


def parse_mcp_response(raw: str) -> Any:
    text = raw.strip()
    if text.startswith("data:"):
        chunks = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("data:"):
                value = line[5:].strip()
                if value and value != "[DONE]":
                    chunks.append(json.loads(value))
        return chunks[-1] if chunks else {}
    return json.loads(text)


def _can_fallback_to_legacy(exc: McpClientError) -> bool:
    return exc.http_status in {400, 404, 405} or exc.rpc_code in {-32601, -32022}


def _rpc_error(raw: str) -> tuple[int | None, str]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None, ""
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        return None, ""
    return error.get("code"), str(error.get("message") or "")
