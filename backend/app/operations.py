"""Bounded operational events. Never store user input, identifiers or exception text."""

import json
import logging
import shutil
import time
from logging.handlers import RotatingFileHandler
from functools import lru_cache
from pathlib import Path

from . import database as db


@lru_cache(maxsize=4)
def writer(path: Path):
    handler = RotatingFileHandler(
        path, maxBytes=256 * 1024, backupCount=3, encoding="utf8"
    )
    logger = logging.Logger("plan.operations")
    logger.addHandler(handler)
    return logger


def record(component, status, duration=0):
    event = dict(
        at=int(time.time()),
        component=component,
        status=str(status),
        ms=int(duration * 1000),
    )
    try:
        writer(db.DATA_DIR / "operations.jsonl").info(json.dumps(event))
    except OSError:
        logging.warning("Plan operational log unavailable")


def overview():
    disk = shutil.disk_usage(db.DATA_DIR)
    events = []
    path = db.DATA_DIR / "operations.jsonl"
    for candidate in (path, path.with_suffix(".jsonl.1")):
        try:
            lines = candidate.read_text(encoding="utf8", errors="replace").splitlines()
        except OSError:
            # A rotation or missing log must not block the operations page.
            continue
        for line in reversed(lines):
            try:
                event = json.loads(line)
                events.append(
                    {k: event[k] for k in ("at", "component", "status", "ms")}
                )
            except (ValueError, KeyError, TypeError):
                continue
            if len(events) == 60:
                break
        if len(events) == 60:
            break
    try:
        backup_at = int((db.DATA_DIR / "verified-backup").stat().st_mtime)
    except OSError:
        backup_at = None
    return dict(
        events=events,
        freeMB=disk.free // 1048576,
        usedPercent=round(100 * disk.used / disk.total, 1),
        backupAt=backup_at,
    )
