from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid
from typing import Any
from urllib.parse import urlsplit
from .secrets import resolve_secret


MCP_PROTOCOL_VERSION = "2026-07-28"
LEGACY_PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "plan-ai-console", "version": "0.2.0"}


class McpClientError(RuntimeError):
    def __init__(self, message: str, *, http_status: int | None = None, rpc_code: int | None = None) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.rpc_code = rpc_code


def _request_origin(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(url)
    if parts.username is not None or parts.password is not None:
        raise ValueError('Redirect credentials are not allowed')
    scheme = parts.scheme.lower()
    port = parts.port if parts.port is not None else {'http': 80, 'https': 443}.get(scheme)
    return scheme, (parts.hostname or '').lower(), port


class _SameOriginRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            same_origin = _request_origin(req.full_url) == _request_origin(newurl)
        except ValueError:
            same_origin = False
        if not same_origin:
            fp.close()
            raise McpClientError('MCP 拒绝跨源重定向，请直接配置已核实的服务端点')
        if code in {307, 308}:
            # These statuses preserve the RPC method and body within the configured origin.
            return urllib.request.Request(newurl, data=req.data, headers=dict(req.headers),
                                          origin_req_host=req.origin_req_host, unverifiable=True,
                                          method=req.get_method())
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_request(request: urllib.request.Request, timeout: int) -> Any:
    return urllib.request.build_opener(_SameOriginRedirect()).open(request, timeout=timeout)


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
        session=connection.get("_session"),
    )
    tools = result.get("tools", []) if isinstance(result, dict) else []
    if not isinstance(tools, list):
        raise McpClientError("MCP tools/list 返回格式不正确")
    return {
        **{key: value for key, value in connection.items() if key != "_session"},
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

    session: dict[str, str] = {}
    result = initialize(endpoint_url, timeout=timeout, auth_token=auth_token, session=session)
    return {
        "protocol_version": str(result.get("protocolVersion") or LEGACY_PROTOCOL_VERSION),
        "protocol_mode": "legacy",
        "_session": session,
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
    session: dict[str, str] = {}
    if not protocol_version or protocol_mode not in {"modern", "legacy"}:
        connection = discover_server(endpoint_url, timeout=min(timeout, 10), auth_token=auth_token)
        protocol_version = connection["protocol_version"]
        protocol_mode = connection["protocol_mode"]
        session = connection.get("_session", {})
    elif protocol_mode == "legacy":
        initialized = initialize(endpoint_url, timeout=min(timeout, 10), auth_token=auth_token, session=session)
        protocol_version = initialized["protocolVersion"]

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
        session=session,
    )
    return result if isinstance(result, dict) else {"resultType": "complete", "result": result}


def initialize(endpoint_url: str, timeout: int = 10, auth_token: str = "", *, session: dict[str, str] | None = None) -> dict[str, Any]:
    session = session if session is not None else {}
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
        session=session,
    )
    if not isinstance(result, dict) or result.get("protocolVersion") != LEGACY_PROTOCOL_VERSION:
        raise McpClientError("MCP 服务返回了客户端不支持的协商版本")
    call_json_rpc(endpoint_url, "notifications/initialized", {}, timeout=timeout,
                  protocol_version=result["protocolVersion"], auth_token=auth_token,
                  session=session, notification=True)
    return result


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
    session: dict[str, str] | None = None,
    notification: bool = False,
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
    if notification:
        payload.pop("id")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if include_protocol_header and protocol_version:
        headers["MCP-Protocol-Version"] = protocol_version
    if session and session.get("id"):
        headers["Mcp-Session-Id"] = session["id"]
    if protocol_mode == "modern":
        headers["Mcp-Method"] = method
        name = request_params.get("name") or request_params.get("uri")
        if name:
            headers["Mcp-Name"] = str(name)
    if auth_token.strip():
        token = resolve_secret(auth_token)
        headers["Authorization"] = token if token.lower().startswith("bearer ") else f"Bearer {token}"

    request = urllib.request.Request(
        endpoint_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with _open_request(request, timeout=timeout) as response:
            response_headers = getattr(response, "headers", {})
            if session is not None and response_headers.get("Mcp-Session-Id"):
                session["id"] = response_headers["Mcp-Session-Id"]
            if notification:
                return {}
            raw = read_rpc_response(response, str(payload["id"]))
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

    try:
        data = parse_mcp_response(raw, expected_id=str(payload["id"]))
    except (ValueError, UnicodeError) as exc:
        raise McpClientError("MCP 响应不是有效 JSON/SSE") from exc
    if not isinstance(data, dict):
        raise McpClientError("MCP 返回不是 JSON-RPC 对象")
    if data.get("id") != payload["id"] or data.get("jsonrpc") != "2.0":
        raise McpClientError("MCP 响应 request ID 或 JSON-RPC 版本不匹配")
    if data.get("error"):
        error = data["error"]
        rpc_code = error.get("code") if isinstance(error, dict) else None
        message = error.get("message") if isinstance(error, dict) else str(error)
        raise McpClientError(message or "MCP 调用失败", rpc_code=rpc_code)
    return data.get("result", {})


def read_rpc_response(response: Any, expected_id: str) -> str:
    limit = 2 * 1024 * 1024
    if "text/event-stream" not in getattr(response, "headers", {}).get("Content-Type", ""):
        body = response.read(limit + 1)
        if len(body) > limit:
            raise McpClientError("MCP 响应超过 2MB 限制")
        return body.decode("utf-8")
    # Stop on the matching response, even when the SSE connection stays open.
    frame: list[str] = []
    total = 0
    while True:
        line = response.readline(limit + 1)
        total += len(line)
        if total > limit:
            raise McpClientError("MCP 事件流超过 2MB 限制")
        if line in {b"\n", b"\r\n", b""}:
            raw = "".join(frame)
            frame = []
            data = parse_mcp_response(raw, expected_id=expected_id) if raw.strip() else {}
            if isinstance(data, dict) and data.get("id") == expected_id:
                return json.dumps(data)
            if not line:
                raise McpClientError("MCP 事件流在返回匹配的响应前结束")
        else:
            frame.append(line.decode("utf-8"))


def parse_mcp_response(raw: str, expected_id: str | None = None) -> Any:
    text = raw.strip()
    if not text:
        return {}
    if text.startswith(("{", "[")):
        data = json.loads(text)
        chunks = data if isinstance(data, list) else [data]
    else:
        chunks = []
        for event in text.replace("\r\n", "\n").split("\n\n"):
            value = "\n".join(line[5:].lstrip(" ") for line in event.splitlines() if line.startswith("data:"))
            if value and value != "[DONE]":
                chunks.append(json.loads(value))
    if expected_id is not None:
        return next((item for item in chunks if isinstance(item, dict) and item.get("id") == expected_id), {})
    return chunks[-1] if chunks else {}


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
