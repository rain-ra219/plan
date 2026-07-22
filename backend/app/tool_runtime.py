from __future__ import annotations

import logging
import threading

from .tool_registry import list_tool_manifests
from .workflow_registry import load_entrypoint


logger = logging.getLogger(__name__)
_started = False
_lock = threading.Lock()


def start_registered_tool_runtimes() -> None:
    global _started
    with _lock:
        if _started:
            return
        _started = True
        for manifest in list_tool_manifests():
            if manifest.get("registryStatus") != "valid" or not manifest.get("enabled", True):
                continue
            entrypoints = manifest.get("entrypoints", {})
            start_entrypoint = entrypoints.get("start") if isinstance(entrypoints, dict) else None
            if not start_entrypoint:
                continue
            try:
                load_entrypoint(str(start_entrypoint))()
            except Exception:
                logger.exception("failed to start tool runtime: %s", manifest.get("id"))

