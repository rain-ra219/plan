"""Opt-in monthly reservation ledger for calls through the shared model client."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4
from urllib.parse import urlsplit
import json
from contextlib import contextmanager

from .database import get_conn, now_iso
from .catalog import load, save

KEY = "model.budget"
DEFAULT = {"monthly": 0, "reserve": 0, "version": 0}


def period():
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m")


def entries(conn, month):
    rows = conn.execute(
        "SELECT value FROM app_settings WHERE key LIKE ? ORDER BY updated_at DESC",
        ("plan.v11.bill." + month + ".%",),
    )
    return [json.loads(r[0]) for r in rows]


def total(rows):
    return sum(r["actual"] if r["actual"] is not None else r["reserved"] for r in rows)


def overview(conn, month):
    rows = entries(conn, month)
    return dict(
        settings=load(conn, KEY, DEFAULT), month=month, total=total(rows), calls=rows
    )


@contextmanager
def meter(endpoint, payload, purpose):
    from tools.model_provider.breaker import ModelProviderError

    key = None
    with get_conn() as conn:
        if load(conn, KEY, DEFAULT)["monthly"]:
            conn.execute("BEGIN IMMEDIATE")
            settings = load(conn, KEY, DEFAULT)
            month = period()
            if settings["monthly"]:
                if (
                    total(entries(conn, month)) + settings["reserve"]
                    > settings["monthly"]
                ):
                    raise ModelProviderError("模型月预算剩余不足，请联系管理员")
                ticket = uuid4().hex
                key = "bill." + month + "." + ticket
                row = dict(
                    id=ticket,
                    created=now_iso(),
                    model=payload.get("model", ""),
                    host=urlsplit(endpoint).hostname,
                    purpose=purpose,
                    reserved=settings["reserve"],
                    actual=None,
                    version=settings["version"],
                    status="pending",
                )
                save(conn, key, row)
    receipt = {}
    try:
        yield receipt
    finally:
        if key:
            with get_conn() as conn:
                conn.execute("BEGIN IMMEDIATE")
                row = load(conn, key, {})
                if row and row["actual"] is None:
                    row.update(status="returned" if "body" in receipt else "unknown")
                    try:
                        usage = (
                            json.loads(receipt.get("body", b"{}")).get("usage") or {}
                        )
                        row["tokens"] = {
                            k: usage[k]
                            for k in (
                                "prompt_tokens",
                                "completion_tokens",
                                "total_tokens",
                            )
                            if type(usage.get(k)) is int
                        }
                    except (ValueError, TypeError, AttributeError):
                        pass
                    save(conn, key, row)
