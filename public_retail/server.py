"""Public-data workbench and read-only MCP endpoint; loopback by default."""
from __future__ import annotations

import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .service import TOOLS, RetailStore

PROTOCOL_VERSION = "2026-07-28"


def handle_rpc(store: RetailStore, payload: dict) -> dict | None:
    request_id, method = payload.get("id"), payload.get("method")
    params = payload.get("params", {})
    if not isinstance(params, dict):
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32602, "message": "params must be an object"}}
    info = {"name": "plan-public-retail", "version": "1.0.0"}
    if method == "notifications/initialized":
        return None
    if method == "server/discover":
        result = {"resultType": "complete", "supportedVersions": [PROTOCOL_VERSION],
                  "capabilities": {"tools": {}}, "_meta": {"io.modelcontextprotocol/serverInfo": info},
                  "instructions": "只读 UCI 历史公开交易；不代表实时 ERP，没有签收、退款完成、库存或售后制度。"}
    elif method == "initialize":
        result = {"protocolVersion": "2025-06-18", "serverInfo": info, "capabilities": {"tools": {}}}
    elif method == "tools/list":
        result = {"resultType": "complete", "tools": TOOLS}
    elif method == "tools/call":
        try:
            data = store.call(params.get("name"), params.get("arguments", {}))
            result = {"resultType": "complete", "structuredContent": data,
                      "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}
        except (ValueError, sqlite3.Error) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "公开数据查询暂不可用"
            result = {"isError": True, "content": [{"type": "text", "text": message}]}
    else:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "unknown method"}}
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def create_server(database: Path, port: int = 18011, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    store = RetailStore(database)
    store.call("get_dataset_info", {})

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                self.respond(200, Path(__file__).with_name("workbench.html").read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/health":
                self.json_response(200, {"status": "ok", "data_kind": "public_historical"})
            elif self.path == "/dataset":
                self.json_response(200, store.call("get_dataset_info", {}))
            else:
                self.json_response(404, {"error": "Not found"})

        def do_POST(self):
            if self.path not in {"/mcp", "/query"}:
                self.json_response(404, {"error": "Not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                # Drain modest over-limit bodies before replying: closing with unread
                # bytes can reset the connection on Windows and hide the HTTP error.
                # Bound both the read size and wait; never consume an arbitrary upload.
                self.connection.settimeout(10)
                body = self.rfile.read(min(max(length, 0), 65536))
                if not 0 < length <= 16384:
                    raise ValueError("请求大小必须在 1—16384 字节之间")
                payload = json.loads(body)
                if not isinstance(payload, dict):
                    raise ValueError("请求必须是 JSON 对象")
                if self.path == "/mcp":
                    result = handle_rpc(store, payload)
                    if result is None:
                        self.respond(202, b"", "application/json")
                    else:
                        self.json_response(200, result)
                else:
                    self.json_response(200, store.call(payload.get("tool"), payload.get("arguments", {})))
            except (ValueError, UnicodeDecodeError) as exc:
                self.json_response(400, {"error": str(exc)})
            except TimeoutError:
                self.json_response(408, {"error": "读取请求超时"})
            except sqlite3.Error:
                self.json_response(503, {"error": "数据查询暂不可用"})

        def respond(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def json_response(self, status, data):
            self.respond(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer((host, port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("test_outputs/public-retail/retail.sqlite3"))
    parser.add_argument("--port", type=int, default=18011)
    parser.add_argument("--host", default="127.0.0.1", help="Use 0.0.0.0 only within the private Docker network")
    args = parser.parse_args()
    server = create_server(args.db, args.port, args.host)
    print(f"Public historical data workbench: http://{args.host}:{server.server_port} ; MCP: /mcp", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
