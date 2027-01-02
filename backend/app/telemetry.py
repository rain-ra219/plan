"""Small request-scoped traces. No prompts, credentials or chain of thought."""
from __future__ import annotations

import logging
import sqlite3
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from typing import Any

from .database import now_iso, to_json
from .chat_limits import chat_slot

_trace: ContextVar[dict | None] = ContextVar("chat_trace", default=None)


@contextmanager
def capture_usage():
    trace = {"model_calls": []}
    token = _trace.set(trace)
    try:
        yield trace["model_calls"]
    finally:
        _trace.reset(token)


def record(key: str, value: Any) -> None:
    trace = _trace.get()
    if trace is not None:
        trace[key] = value


def record_usage(model: str, usage: Any) -> None:
    trace = _trace.get()
    if trace is not None:
        trace.setdefault("model_calls", []).append({
            "model": model,
            "usage": {key: usage[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                      if isinstance(usage, dict) and isinstance(usage.get(key), (int, float))},
        })


@contextmanager
def stage(name: str):
    started = time.perf_counter()
    try:
        yield
    finally:
        trace = _trace.get()
        if trace is not None:
            trace.setdefault("stages_ms", {})[name] = round((time.perf_counter() - started) * 1000, 2)


def traced_chat(function):
    @wraps(function)
    def run(conn, *args, **kwargs):
        trace = {"id": f"trace_{uuid.uuid4().hex}", "started_at": now_iso(), "status": "running"}
        token = _trace.set(trace)
        started = time.perf_counter()
        result = None
        try:
            with chat_slot(conn, kwargs.get("user_id", "")):
                result = function(conn, *args, **kwargs)
            trace["status"] = "success"
            result["assistant_message"]["trace"] = trace
            return result
        except Exception as exc:
            trace["status"] = "failed"
            trace["error_type"] = type(exc).__name__
            conn.rollback()
            raise
        finally:
            trace["total_ms"] = round((time.perf_counter() - started) * 1000, 2)
            session_id = result["session"]["id"] if result else kwargs.get("session_id", "")
            try:
                conn.execute("""INSERT INTO chat_traces (id, user_id, session_id, summary_json, created_at)
                    VALUES (?, ?, ?, ?, ?)""", (trace["id"], kwargs.get("user_id", ""), session_id, to_json(trace), now_iso()))
                if result:
                    conn.execute("UPDATE chat_messages SET trace_id=? WHERE id=?", (trace["id"], result["assistant_message"]["id"]))
                conn.commit()
            except (sqlite3.Error, getattr(conn, 'driver_error', sqlite3.Error)):
                conn.rollback()
                trace["persisted"] = False
                logging.getLogger(__name__).exception("Unable to persist chat trace %s", trace["id"])
            finally:
                _trace.reset(token)
    return run
