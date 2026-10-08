"""Verify public-data MCP results against independent workbook-derived references."""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
from app.mcp_client import call_tool, discover_tools  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "test_outputs/public-retail/retail.sqlite3")
    parser.add_argument("--cases", type=Path, default=ROOT / "evals/public_retail/tool-cases.jsonl")
    parser.add_argument("--output", type=Path, default=ROOT / "evals/public_retail/tool-verification.json")
    parser.add_argument("--endpoint", help="Verify an already running read-only public-data MCP service")
    args = parser.parse_args()
    cases = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not cases or len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Cases must be nonempty with unique IDs")
    server = thread = None
    endpoint = args.endpoint
    if not endpoint:
        from public_retail.server import create_server

        server = create_server(args.db, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        endpoint = f"http://127.0.0.1:{server.server_port}/mcp"
    results = []
    try:
        discovery = discover_tools(endpoint)
        for case in cases:
            started = time.perf_counter()
            try:
                response = call_tool(endpoint, case["tool"], case["arguments"],
                                     protocol_mode=discovery["protocol_mode"], protocol_version=discovery["protocol_version"])
                if response.get("isError"):
                    raise ValueError("MCP query returned isError")
                content = response["structuredContent"]
                if content["source"]["source_xlsx_sha256"] != case["source_xlsx_sha256"]:
                    raise ValueError("Reference and tool use different workbook versions")
                actual = content["summary"]
                differences = {key: {"expected": value, "actual": actual.get(key)} for key, value in case["expected"].items()
                               if (Decimal(str(actual.get(key))) != Decimal(str(value)) if key == "signed_line_value_gbp" else actual.get(key) != value)}
                results.append({"id": case["id"], "category": case["category"], "passed": not differences,
                                "differences": differences, "actual": actual,
                                "latency_ms": round((time.perf_counter() - started) * 1000, 3)})
            except Exception as exc:
                results.append({"id": case["id"], "category": case["category"], "passed": False, "error": str(exc)})
    finally:
        if server:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
    measured = [item["latency_ms"] for item in results if "latency_ms" in item]
    report = {"created_at": datetime.now(timezone.utc).isoformat(), "mode": "real_public_data_readonly_mcp_contract",
              "transport": "actual HTTP using existing app.mcp_client", "model": "not_called",
              "service_mode": "existing_endpoint" if args.endpoint else "temporary_loopback",
              "cases_sha256": hashlib.sha256(args.cases.read_bytes()).hexdigest(),
              "cases": len(cases), "passed": sum(item["passed"] for item in results),
              "failed": sum(not item["passed"] for item in results), "tool_count": len(discovery["tools"]),
              "serial_tool_p50_ms": statistics.median(measured) if measured else None,
              "answer_factual_accuracy": None, "natural_language_routing_accuracy": None,
              "business_user_acceptance": None, "limitations": "Tool contract verification, not LLM accuracy, load testing or enterprise adoption.",
              "results": results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "results"}, ensure_ascii=False, indent=2))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
