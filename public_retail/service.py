from __future__ import annotations

import json
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from jsonschema import Draft202012Validator

from .dataset import money, open_readonly

TOOLS = [
    {"name": "get_dataset_info", "title": "公开交易数据来源与边界", "description": "查看 UCI 历史交易快照的来源、时间、字段缺失及统计口径；不是实时业务。",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "get_invoice", "title": "核查历史交易单", "description": "按 InvoiceNo 查询公开历史交易的记录金额、取消标记、明细及原始 Excel 行号。不提供签收、退款完成或售后期限。",
     "inputSchema": {"type": "object", "properties": {
         "invoice_no": {"type": "string", "pattern": "^[A-Za-z0-9-]{1,32}$"},
         "offset": {"type": "integer", "minimum": 0, "maximum": 100000},
         "limit": {"type": "integer", "minimum": 1, "maximum": 50}}, "required": ["invoice_no"], "additionalProperties": False}},
    {"name": "get_customer_summary", "title": "汇总公开客户编号的交易", "description": "按公开数据集中的 CustomerID 汇总历史交易。不包含真实姓名、联系方式、负责人或员工权限。",
     "inputSchema": {"type": "object", "properties": {"customer_id": {"type": "string", "pattern": "^[0-9]{1,12}$"}},
                     "required": ["customer_id"], "additionalProperties": False}},
    {"name": "summarize_period", "title": "汇总历史期间记录", "description": "按日期区间汇总记录行数、带符号金额、取消行和缺失客户。起日包含、止日不包含；金额不是经审计营收。",
     "inputSchema": {"type": "object", "properties": {
         "start_date": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"},
         "end_date": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"}},
         "required": ["start_date", "end_date"], "additionalProperties": False}},
]
for tool in TOOLS:
    tool["annotations"] = {"readOnlyHint": True, "destructiveHint": False}

SUMMARY_SQL = """SELECT COUNT(*) AS row_count, COALESCE(SUM(line_value_micro_gbp),0) AS value_units,
    COALESCE(SUM(is_cancellation),0) AS cancellation_row_count,
    COALESCE(SUM(customer_id IS NULL),0) AS missing_customer_row_count,
    COUNT(DISTINCT invoice_no) AS invoice_count, COUNT(DISTINCT customer_id) AS customer_count
    FROM transactions WHERE """


class RetailStore:
    def __init__(self, database: Path):
        self.database = database

    def call(self, name: str, arguments: dict) -> dict:
        tool = next((item for item in TOOLS if item["name"] == name), None)
        if not tool:
            raise ValueError("不支持的查询工具")
        errors = list(Draft202012Validator(tool["inputSchema"]).iter_errors(arguments))
        if errors:
            raise ValueError("参数不符合查询格式：" + errors[0].message)
        with closing(open_readonly(self.database)) as conn:
            manifest = json.loads(conn.execute("SELECT value FROM metadata WHERE key='manifest'").fetchone()[0])
            if name == "get_dataset_info":
                return manifest
            source = {"dataset": manifest["dataset"], "source_url": manifest["source_url"],
                      "source_xlsx_sha256": manifest["source_xlsx_sha256"], "currency": "GBP",
                      "observed_start": manifest["profile"]["first_record_at"], "observed_end": manifest["profile"]["last_record_at"],
                      "data_kind": "real_public_historical_transactions", "not_live": True}
            if name == "get_invoice":
                invoice = arguments["invoice_no"]
                summary = self._summary(conn, "invoice_no=?", (invoice,))
                offset, limit = arguments.get("offset", 0), arguments.get("limit", 20)
                items = [dict(row) for row in conn.execute("""SELECT source_row, stock_code, description, quantity,
                    invoice_date, unit_price_micro_gbp, line_value_micro_gbp, customer_id, country, is_cancellation
                    FROM transactions WHERE invoice_no=? ORDER BY source_row LIMIT ? OFFSET ?""", (invoice, limit, offset))]
                for item in items:
                    item["unit_price_gbp"] = money(item.pop("unit_price_micro_gbp"))
                    item["line_value_gbp"] = money(item.pop("line_value_micro_gbp"))
                next_offset = offset + len(items)
                result = {"found": summary["row_count"] > 0, "invoice_no": invoice, "summary": summary,
                          "items": items, "next_offset": next_offset if next_offset < summary["row_count"] else None}
            elif name == "get_customer_summary":
                customer = arguments["customer_id"]
                summary = self._summary(conn, "customer_id=?", (customer,))
                row = conn.execute("""SELECT invoice_no, invoice_date, source_row FROM transactions
                    WHERE customer_id=? ORDER BY invoice_date DESC, invoice_no DESC, source_row DESC LIMIT 1""", (customer,)).fetchone()
                result = {"found": summary["row_count"] > 0, "customer_id": customer, "summary": summary,
                          "latest_observed_record": dict(row) if row else None}
            else:
                start, end = date.fromisoformat(arguments["start_date"]), date.fromisoformat(arguments["end_date"])
                if start >= end or (end - start).days > 3660:
                    raise ValueError("日期区间必须递增且不超过十年；止日不包含")
                summary = self._summary(conn, "invoice_date>=? AND invoice_date<?", (str(start), str(end)))
                first = date.fromisoformat(manifest["profile"]["first_record_at"][:10])
                last = date.fromisoformat(manifest["profile"]["last_record_at"][:10]) + timedelta(days=1)
                result = {"found": summary["row_count"] > 0, "start_date": str(start), "end_date_exclusive": str(end),
                          "extends_beyond_observed_dates": start < first or end > last, "summary": summary}
            return {**result, "source": source,
                    "interpretation": "记录金额为逐行 Quantity × UnitPrice 的带符号求和；保留重复、取消、缺失客户和异常价格。",
                    "unavailable_fields": ["delivery_time", "refund_completion", "return_policy", "live_inventory", "customer_name"]}

    @staticmethod
    def _summary(conn, where: str, parameters: tuple) -> dict:
        summary = dict(conn.execute(SUMMARY_SQL + where, parameters).fetchone())
        summary["signed_line_value_gbp"] = money(summary.pop("value_units"))
        return summary
