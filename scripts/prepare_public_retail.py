"""Download, preserve and profile the UCI dataset; never reads app credentials."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sqlite3
import sys
import urllib.request
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from public_retail.dataset import (  # noqa: E402
    ATTRIBUTION, DOWNLOAD_URL, HEADERS, LICENSE_URL, SOURCE_URL, ZIP_SHA256,
    create_schema, normalize_row,
)


def reference_add(groups: dict, key: str, row_number: int, raw: tuple) -> None:
    # Deliberately computed from workbook values with Decimal, independently of
    # SQL and the MCP query implementation. Retain all rows, including duplicates.
    group = groups.setdefault(key, {"row_count": 0, "signed_line_value_gbp": Decimal(0),
                                    "cancellation_row_count": 0, "missing_customer_row_count": 0,
                                    "invoices": set(), "customers": set(), "first_source_row": row_number})
    group["row_count"] += 1
    group["signed_line_value_gbp"] += Decimal(str(raw[3])) * Decimal(str(raw[5]))
    group["cancellation_row_count"] += int(str(raw[0]).upper().startswith("C"))
    group["missing_customer_row_count"] += int(raw[6] is None)
    group["invoices"].add(str(raw[0]))
    if raw[6] is not None:
        group["customers"].add(str(int(raw[6])))


def expected(group: dict) -> dict:
    return {"row_count": group["row_count"], "signed_line_value_gbp": format(group["signed_line_value_gbp"], "f"),
            "cancellation_row_count": group["cancellation_row_count"],
            "missing_customer_row_count": group["missing_customer_row_count"],
            "invoice_count": len(group["invoices"]), "customer_count": len(group["customers"])}


def write_cases(groups: dict, output: Path, source_hash: str) -> None:
    cases = []
    invoices, customers, months = groups["invoices"], groups["customers"], groups["months"]
    ranked = lambda values: sorted(values, key=lambda key: hashlib.sha256(key.encode()).hexdigest())
    buckets = {
        "invoice_regular": [key for key, value in invoices.items() if not key.upper().startswith("C") and not value["missing_customer_row_count"]],
        "invoice_cancellation": [key for key in invoices if key.upper().startswith("C")],
        "invoice_missing_customer": [key for key, value in invoices.items() if value["missing_customer_row_count"] and not key.upper().startswith("C")],
    }

    def add(category, question, name, arguments, group):
        cases.append({"id": f"public-{len(cases) + 1:03}", "category": category, "question": question,
                      "tool": name, "arguments": arguments, "expected": expected(group),
                      "first_source_row": group["first_source_row"], "source_xlsx_sha256": source_hash,
                      "question_origin": "project-authored template over real public transactions",
                      "gold_origin": "independent Decimal aggregation while reading source workbook",
                      "review_status": "not_reviewed_by_business_user"})

    for category, candidates in buckets.items():
        for invoice in ranked(candidates)[:8]:
            add(category, f"核查历史交易单 {invoice} 的明细行数、记录金额及取消标记。", "get_invoice", {"invoice_no": invoice}, invoices[invoice])
    for customer in ranked(customers)[:24]:
        add("customer_summary", f"公开客户编号 {customer} 在数据快照中的交易概况是什么？", "get_customer_summary",
            {"customer_id": customer}, customers[customer])
    for month, group in sorted(months.items()):
        year, number = map(int, month.split("-"))
        end = f"{year + 1}-01-01" if number == 12 else f"{year}-{number + 1:02}-01"
        add("period_summary", f"汇总 {month} 的历史交易记录，并说明客户缺失和取消行数量。", "summarize_period",
            {"start_date": month + "-01", "end_date": end}, group)
    output.write_text("".join(json.dumps(case, ensure_ascii=False) + "\n" for case in cases), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Download the attributed public ZIP from UCI")
    parser.add_argument("--directory", type=Path, default=ROOT / "test_outputs/public-retail")
    parser.add_argument("--evidence-directory", type=Path, default=ROOT / "evals/public_retail")
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    args.evidence_directory.mkdir(parents=True, exist_ok=True)
    archive = args.directory / "online-retail.zip"
    if not archive.exists() and args.download:
        with urllib.request.urlopen(DOWNLOAD_URL, timeout=60) as response:
            data = response.read(35 * 1024 * 1024 + 1)
        if len(data) > 35 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != ZIP_SHA256:
            raise ValueError("Unexpected UCI archive size/hash; review source before importing")
        archive.write_bytes(data)
    raw_zip = archive.read_bytes()
    if hashlib.sha256(raw_zip).hexdigest() != ZIP_SHA256:
        raise ValueError("Source ZIP differs from the verified public release")
    database = args.directory / "retail.sqlite3"
    if database.exists():
        raise FileExistsError("Choose a fresh --directory; existing datasets are never overwritten")
    from openpyxl import load_workbook
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as package:
        if package.getinfo("Online Retail.xlsx").file_size > 30 * 1024 * 1024:
            raise ValueError("Unexpected workbook size")
        workbook_bytes = package.read("Online Retail.xlsx")
    workbook_hash = hashlib.sha256(workbook_bytes).hexdigest()
    workbook = load_workbook(io.BytesIO(workbook_bytes), read_only=True, data_only=True)
    rows = workbook.active.iter_rows(values_only=True)
    if tuple(next(rows)) != HEADERS:
        raise ValueError("Unexpected source schema")
    references = {"invoices": {}, "customers": {}, "months": {}}
    invalid = []
    source_rows = 0
    staging = database.with_suffix(".building")
    try:
        with closing(sqlite3.connect(staging)) as conn:
            create_schema(conn)
            batch = []
            for row_number, raw in enumerate(rows, start=2):
                source_rows += 1
                try:
                    row = normalize_row(row_number, raw)
                except (ValueError, TypeError, ArithmeticError) as exc:
                    invalid.append({"source_row": row_number, "reason": str(exc)})
                    continue
                batch.append(row)
                reference_add(references["invoices"], str(raw[0]), row_number, raw)
                if raw[6] is not None:
                    reference_add(references["customers"], str(int(raw[6])), row_number, raw)
                reference_add(references["months"], raw[4].strftime("%Y-%m"), row_number, raw)
                if len(batch) == 5000:
                    conn.executemany("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", batch)
                    batch.clear()
                if source_rows % 100000 == 0:
                    print(f"Read {source_rows:,} source rows", flush=True)
            conn.executemany("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", batch)
            conn.executescript("""
                CREATE INDEX idx_public_invoice ON transactions(invoice_no, source_row);
                CREATE INDEX idx_public_customer ON transactions(customer_id, invoice_date);
                CREATE INDEX idx_public_date ON transactions(invoice_date);
            """)
            conn.row_factory = sqlite3.Row
            profile = dict(conn.execute("""SELECT COUNT(*) AS row_count,
                COUNT(DISTINCT invoice_no) AS invoice_count, COUNT(DISTINCT customer_id) AS customer_count,
                COUNT(DISTINCT country) AS country_count, MIN(invoice_date) AS first_record_at,
                MAX(invoice_date) AS last_record_at, SUM(customer_id IS NULL) AS missing_customer_rows,
                SUM(description IS NULL OR TRIM(description)='') AS missing_description_rows,
                SUM(quantity<0) AS negative_quantity_rows, SUM(unit_price_micro_gbp=0) AS zero_price_rows,
                SUM(unit_price_micro_gbp<0) AS negative_price_rows, SUM(is_cancellation) AS cancellation_rows,
                COUNT(*)-COUNT(DISTINCT row_fingerprint) AS duplicate_rows_retained
                FROM transactions""").fetchone())
            manifest = {"dataset": "UCI Online Retail", "data_kind": "real_public_historical_transactions",
                        "source_url": SOURCE_URL, "download_url": DOWNLOAD_URL, "attribution": ATTRIBUTION,
                        "license": "CC BY 4.0", "license_url": LICENSE_URL,
                        "source_zip_sha256": ZIP_SHA256, "source_xlsx_sha256": workbook_hash,
                        "prepared_at": datetime.now(timezone.utc).isoformat(), "source_rows": source_rows,
                        "imported_rows": profile["row_count"], "rejected_rows": invalid, "profile": profile,
                        "transformations": ["Original row numbers retained; first data row is Excel row 2",
                                            "IDs normalized to strings; blank customer stays null",
                                            "Prices stored as exact integer millionths of GBP; no float sums",
                                            "No deduplication, cancellation deletion or missing-customer imputation"],
                        "limitations": ["Historical snapshot, not live ERP", "No delivery, refund completion, inventory or policy fields",
                                        "Cancellation marker does not prove completed refund; negative quantity has other possible causes",
                                        "Signed line value is not certified revenue, profit or paid amount",
                                        "Questions are authored by this project, not collected from employees"]}
            conn.execute("INSERT INTO metadata VALUES ('manifest', ?)", (json.dumps(manifest, ensure_ascii=False),))
            conn.commit()
            if source_rows != 541909 or invalid:
                raise ValueError(f"Unexpected row count or rejected records: {source_rows=}, {len(invalid)=}")
        staging.replace(database)
    finally:
        workbook.close()
    (args.evidence_directory / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    write_cases(references, args.evidence_directory / "tool-cases.jsonl", workbook_hash)
    print(json.dumps({"database": str(database), "profile": profile}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
