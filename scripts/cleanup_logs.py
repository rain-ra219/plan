"""Preview retention cleanup; --apply explicitly deletes only old log rows.

Business records, uploaded documents, assets, conversations and queue tasks stay.
"""
import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.database import BEIJING_TZ, get_conn  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--days", type=int, default=30)
parser.add_argument("--apply", action="store_true")
args = parser.parse_args()
if args.days < 7:
    parser.error("Retention must be at least 7 days")
cutoff = (datetime.now(BEIJING_TZ) - timedelta(days=args.days)).isoformat(timespec="seconds")
counts = {}
with get_conn() as conn:
    for table, column in (("chat_traces", "created_at"), ("mcp_call_logs", "started_at"), ("task_logs", "started_at")):
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            continue
        counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} < ?", (cutoff,)).fetchone()[0]
        if args.apply:
            conn.execute(f"DELETE FROM {table} WHERE {column} < ?", (cutoff,))
print(json.dumps({"mode": "applied" if args.apply else "preview", "cutoff": cutoff, "rows": counts}, ensure_ascii=False))
