from __future__ import annotations

import pytest

from erp_mcp.server import CUSTOMER_TOOL, handle_rpc


def call(method: str, params: dict | None = None) -> dict:
    return handle_rpc({"jsonrpc": "2.0", "id": "test-1", "method": method, "params": params or {}})


def test_demo_erp_lists_read_only_customer_tool():
    result = call("tools/list")["result"]

    assert result["tools"][0]["name"] == "get_customer_profile"
    assert result["tools"][0]["annotations"]["readOnlyHint"] is True


@pytest.mark.parametrize(
    ("customer_name", "customer_id", "order_no"),
    [
        ("张三", "ERP-C0001", "ERP-202607-1001"),
        ("李四", "ERP-C0002", "ERP-202607-1002"),
        ("王老五", "ERP-C0003", "ERP-202607-1003"),
    ],
)
def test_demo_erp_returns_customer_profile(customer_name: str, customer_id: str, order_no: str):
    result = call(
        "tools/call",
        {"name": CUSTOMER_TOOL["name"], "arguments": {"customer_name": customer_name}},
    )["result"]

    assert result["resultType"] == "complete"
    assert result["structuredContent"]["found"] is True
    assert result["structuredContent"]["customer"]["customerId"] == customer_id
    assert result["structuredContent"]["customer"]["latestOrder"]["orderNo"] == order_no


def test_demo_erp_requests_missing_customer_name():
    result = call(
        "tools/call",
        {"name": CUSTOMER_TOOL["name"], "arguments": {}},
    )["result"]

    assert result["resultType"] == "input_required"
    assert "customer_name" in result["inputRequests"]
