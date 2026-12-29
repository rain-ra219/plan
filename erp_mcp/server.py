from __future__ import annotations

import csv
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


PROTOCOL_VERSION = "2026-07-28"
LEGACY_PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "plan-demo-erp", "version": "1.0.0"}

CUSTOMERS = {
    "张三": {
        "isDemo": True,
        "customerId": "ERP-C0001",
        "customerName": "张三",
        "company": "华东优选商贸有限公司",
        "contactPhone": "138****5678",
        "region": "上海",
        "customerLevel": "A级重点客户",
        "owner": "王琳",
        "status": "合作中",
        "lastContactAt": "2026-07-29 15:20:00",
        "followUpSummary": "客户关注补货周期和批量采购折扣，建议本周内回访。",
        "latestOrder": {
            "orderNo": "ERP-202607-1001",
            "product": "智能香薰礼盒",
            "quantity": 200,
            "amount": 39800,
            "status": "已签收",
            "signedAt": "2026-07-26",
        },
        "dataUpdatedAt": "2026-07-30 09:00:00",
    },
    "李四": {
        "isDemo": True,
        "customerId": "ERP-C0002",
        "customerName": "李四",
        "company": "深圳云帆电子商务有限公司",
        "contactPhone": "139****2468",
        "region": "广东深圳",
        "customerLevel": "B级成长客户",
        "owner": "陈浩",
        "status": "待跟进",
        "lastContactAt": "2026-07-28 10:10:00",
        "followUpSummary": "客户正在确认海外仓补货计划，需在报价有效期内跟进采购数量。",
        "latestOrder": {
            "orderNo": "ERP-202607-1002",
            "product": "跨境便携榨汁杯",
            "quantity": 120,
            "amount": 21600,
            "status": "已发货",
            "expectedDeliveryAt": "2026-08-02",
        },
        "dataUpdatedAt": "2026-07-30 09:05:00",
    },
    "王老五": {
        "isDemo": True,
        "customerId": "ERP-C0003",
        "customerName": "王老五",
        "company": "北京远山科技有限公司",
        "contactPhone": "137****8899",
        "region": "北京",
        "customerLevel": "A级重点客户",
        "owner": "赵倩",
        "status": "售后处理中",
        "lastContactAt": "2026-07-30 08:45:00",
        "followUpSummary": "客户反馈部分礼盒外包装破损，售后已登记，等待仓库确认补发数量。",
        "latestOrder": {
            "orderNo": "ERP-202607-1003",
            "product": "智能办公礼赠套装",
            "quantity": 80,
            "amount": 55200,
            "status": "售后处理中",
            "signedAt": "2026-07-24",
        },
        "dataUpdatedAt": "2026-07-30 09:10:00",
    },
}

SHIPMENT_TOOL = {
    "name": "get_shipment_tracking",
    "title": "虚拟 ERP · 查询物流进度",
    "description": "仅供演练。按虚拟运单号查询物流，示例 DEMO000001。",
    "inputSchema": {
        "type": "object",
        "properties": {"tracking_number": {"type": "string", "maxLength": 40}},
        "required": ["tracking_number"],
        "additionalProperties": False,
    },
    "annotations": {"readOnlyHint": True, "destructiveHint": False},
}


def query_shipment(arguments):
    number = str(arguments.get("tracking_number", "")).strip().upper()
    with Path(__file__).with_name("shipments.csv").open(encoding="utf-8-sig", newline="") as fp:
        row = next((r for r in csv.DictReader(fp) if r["演练运单号"] == number), None)
    status = "未找到该运单，请核对演练单号。"
    if row:
        status = (
            f"{number} · {row['商品']} · {row['承运方']}\n"
            f"{row['更新时刻（北京时间）']}（北京时间） {row['物流信息']}"
        )
    return {"resultType": "complete", "content": [
        {"type": "text", "text": "【虚拟物流演练】" + status}
    ]}


CUSTOMER_TOOL = {
    "name": "get_customer_profile",
    "title": "查询 ERP 客户档案",
    "description": (
        "按客户姓名查询 ERP 中的实时客户档案，包括联系方式、客户等级、负责人、"
        "跟进状态和最近订单。用户询问某位客户的信息、资料、订单或跟进情况时调用。"
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "customer_name": {
                "type": "string",
                "description": "要查询的客户姓名，例如：张三",
            }
        },
        "required": ["customer_name"],
        "additionalProperties": False,
    },
    "annotations": {"readOnlyHint": True, "destructiveHint": False},
}


def handle_rpc(payload: dict[str, Any]) -> dict[str, Any]:
    request_id = payload.get("id")
    method = payload.get("method")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}

    if method == "server/discover":
        return _success(
            request_id,
            {
                "resultType": "complete",
                "supportedVersions": [PROTOCOL_VERSION],
                "capabilities": {"tools": {"listChanged": False}},
                "instructions": "只提供模拟 ERP 客户档案和物流的只读查询，不执行新增、修改或删除操作。",
                "_meta": {"io.modelcontextprotocol/serverInfo": SERVER_INFO},
            },
        )
    if method == "initialize":
        return _success(
            request_id,
            {
                "protocolVersion": LEGACY_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": "只提供模拟 ERP 客户档案和物流的只读查询。",
            },
        )
    if method == "tools/list":
        return _success(
            request_id,
            {
                "resultType": "complete",
                "tools": [CUSTOMER_TOOL, SHIPMENT_TOOL],
                "ttlMs": 300_000,
                "cacheScope": "private",
            },
        )
    if method == "tools/call":
        handlers = {CUSTOMER_TOOL["name"]: query_customer, SHIPMENT_TOOL["name"]: query_shipment}
        handler = handlers.get(str(params.get("name")))
        if handler is None:
            return _error(request_id, -32602, "未知的 ERP MCP 工具")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        return _success(request_id, handler(arguments))
    return _error(request_id, -32601, f"不支持的方法：{method}")


def query_customer(arguments: dict[str, Any]) -> dict[str, Any]:
    customer_name = str(arguments.get("customer_name") or "").strip()
    if not customer_name:
        return {
            "resultType": "input_required",
            "inputRequests": {
                "customer_name": {
                    "method": "elicitation/create",
                    "params": {"message": "请提供需要查询的客户姓名"},
                }
            },
        }

    customer = CUSTOMERS.get(customer_name)
    structured_content: dict[str, Any]
    if customer:
        structured_content = {"found": True, "source": "demo_erp", "asOfDate": "2026-07-30", "customer": customer}
    else:
        structured_content = {
            "found": False,
            "source": "demo_erp",
            "query": customer_name,
            "message": f"ERP 中没有找到客户“{customer_name}”",
        }
    return {
        "resultType": "complete",
        "structuredContent": structured_content,
        "content": [
            {
                "type": "text",
                "text": json.dumps(structured_content, ensure_ascii=False),
            }
        ],
    }


def _success(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class McpRequestHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/health":
            self._write_json(200, {"status": "ok"})
            return
        self._write_json(404, {"detail": "Not Found"})

    def do_POST(self) -> None:
        if self.path != "/mcp":
            self._write_json(404, {"detail": "Not Found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("JSON-RPC 请求必须是对象")
            response = handle_rpc(payload)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            response = _error(None, -32700, str(exc))
        self._write_json(200, response)

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _write_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    port = int(os.getenv("PORT", "8001"))
    server = ThreadingHTTPServer(("0.0.0.0", port), McpRequestHandler)
    print(f"Demo ERP MCP listening on 0.0.0.0:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
