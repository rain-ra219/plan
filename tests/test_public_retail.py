from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime

import httpx
import pytest

from app.mcp_client import call_tool, discover_tools
from public_retail.dataset import create_schema, normalize_row, open_readonly
from public_retail.server import create_server, handle_rpc
from public_retail.service import RetailStore


@pytest.fixture
def public_store(tmp_path):
    database = tmp_path / "retail.sqlite3"
    day = datetime(2011, 1, 1, 12)
    raw = [
        ("536365", "A", "item", 3, day, 0.1, 12345, "UK"),
        ("536365", "A", "item", 3, day, 0.1, 12345, "UK"),
        ("C536366", "A", "item", -1, day, 0.1, 12345, "UK"),
        ("536367", "B", None, -2, day, 2.001, None, "UK"),
        ("536368", "C", "free", 1, day, 0, 12345, "UK"),
    ]
    manifest = {"dataset": "test fixture", "source_url": "https://example.invalid", "source_xlsx_sha256": "synthetic",
                "profile": {"first_record_at": "2011-01-01T12:00:00", "last_record_at": "2011-01-01T12:00:00"}}
    with closing(sqlite3.connect(database)) as conn:
        create_schema(conn)
        conn.executemany("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         [normalize_row(i, row) for i, row in enumerate(raw, 2)])
        conn.execute("INSERT INTO metadata VALUES ('manifest',?)", (json.dumps(manifest),))
        conn.commit()
    return RetailStore(database)


def test_exact_amount_and_duplicate_rows_are_retained(public_store):
    result = public_store.call("get_invoice", {"invoice_no": "536365", "limit": 1})
    assert result["summary"]["signed_line_value_gbp"] == "0.6"
    assert result["summary"]["row_count"] == 2 and result["next_offset"] == 1
    assert result["items"][0]["source_row"] == 2
    next_page = public_store.call("get_invoice", {"invoice_no": "536365", "offset": 1})
    assert next_page["items"][0]["source_row"] == 3 and next_page["next_offset"] is None


def test_negative_quantity_is_not_automatically_cancellation_or_refund(public_store):
    result = public_store.call("get_invoice", {"invoice_no": "536367"})
    assert result["summary"]["signed_line_value_gbp"] == "-4.002"
    assert result["summary"]["cancellation_row_count"] == 0
    assert result["summary"]["missing_customer_row_count"] == 1
    assert result["items"][0]["customer_id"] is None
    assert "refund_completion" in result["unavailable_fields"]
    cancelled = public_store.call("get_invoice", {"invoice_no": "C536366"})
    assert cancelled["summary"]["cancellation_row_count"] == 1


def test_unknown_customer_and_uncovered_dates_do_not_invent_facts(public_store):
    assert public_store.call("get_customer_summary", {"customer_id": "0"})["found"] is False
    result = public_store.call("summarize_period", {"start_date": "2026-01-01", "end_date": "2026-02-01"})
    assert result["found"] is False and result["extends_beyond_observed_dates"] is True
    assert result["source"]["not_live"] is True


@pytest.mark.parametrize("arguments", [
    {"invoice_no": "536365' OR 1=1--"}, {"invoice_no": "536365", "sql": "DELETE FROM transactions"},
    {"invoice_no": "536365", "limit": 1000}, {"invoice_no": "536365", "offset": -1},
])
def test_query_inputs_are_bounded_and_not_arbitrary_sql(public_store, arguments):
    with pytest.raises(ValueError):
        public_store.call("get_invoice", arguments)


def test_readonly_connection_cannot_modify_or_create_database(public_store, tmp_path):
    with closing(open_readonly(public_store.database)) as conn:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM transactions")
    missing = tmp_path / "missing.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        open_readonly(missing)
    assert not missing.exists()


def test_date_range_and_price_precision_are_validated(public_store):
    for start, end in [("2011-02-30", "2011-03-01"), ("2011-02-01", "2011-01-01")]:
        with pytest.raises(ValueError):
            public_store.call("summarize_period", {"start_date": start, "end_date": end})
    with pytest.raises(ValueError, match="precision"):
        normalize_row(2, ("1", "A", "item", 1, datetime(2011, 1, 1), "0.0000001", None, "UK"))


@pytest.mark.parametrize("oversize", [16385, 32768])
def test_actual_mcp_transport_and_workbench_errors(public_store, oversize):
    server = create_server(public_store.database, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        tools = discover_tools(base_url + "/mcp")
        assert len(tools["tools"]) == 4
        result = call_tool(base_url + "/mcp", "get_invoice", {"invoice_no": "536365"})
        assert result["structuredContent"]["summary"]["row_count"] == 2
        failure = call_tool(base_url + "/mcp", "delete_invoice", {"invoice_no": "536365"})
        assert failure["isError"] is True
        with httpx.Client(base_url=base_url, trust_env=False) as client:
            assert client.get("/").status_code == 200
            assert client.post("/query", content=b"x" * oversize).status_code == 400
            assert client.post("/query", json=[1]).status_code == 400
            assert client.post("/query", json={"tool": "get_invoice", "arguments": {"invoice_no": "536365"}}).status_code == 200
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_malformed_rpc_params_are_rejected(public_store):
    result = handle_rpc(public_store, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": []})
    assert result["error"]["code"] == -32602
