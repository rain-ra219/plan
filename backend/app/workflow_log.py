"""Shared task log persistence. The calling workflow retains its lease and transaction."""

import time
from uuid import uuid4

from .database import now_iso, to_json


def elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def log_task(conn, workflow_run_id, module_id, capability, input_summary, output_summary,
             status, started_at, started_perf, error_message=None, *, workflow_id, retry_count=0):
    def encode(value):
        return value if isinstance(value, str) else to_json(value)

    conn.execute(
        """INSERT INTO task_logs (
            task_id, workflow_id, workflow_run_id, module_id, capability, input_summary,
            output_summary, started_at, ended_at, duration_ms, status, error_message, retry_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (f"task_{uuid4().hex[:12]}", workflow_id, workflow_run_id, module_id, capability,
         encode(input_summary), encode(output_summary), started_at, now_iso(), elapsed_ms(started_perf),
         status, error_message, retry_count),
    )
