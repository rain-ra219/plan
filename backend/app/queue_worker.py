"""Additional knowledge queue worker. Never starts API listeners or external intake."""
import logging
import os
from pathlib import Path
import signal
import sys
import threading
import time

from .database import get_conn
from .pg_runtime import verify_schema
from tools.knowledge_base.worker import process_next_task


STATUS = Path("/tmp/plan-queue-ready")


def main():
    if os.getenv("PLAN_DATABASE") != "postgres":
        raise RuntimeError("Dedicated worker requires PostgreSQL")
    if "--check" in sys.argv:
        with get_conn() as conn:
            verify_schema(conn)
        if not STATUS.exists() or time.time() - STATUS.stat().st_mtime > 90:
            raise SystemExit(1)
        return
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    with get_conn() as conn:
        verify_schema(conn)
    while not stopped.is_set():
        try:
            STATUS.touch()
            if not process_next_task():
                stopped.wait(2)
        except Exception as exc:
            logging.error("Queue polling failed (%s)", type(exc).__name__)
            stopped.wait(5)


if __name__ == "__main__":
    main()
