from __future__ import annotations

import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

from .database import BACKEND_ROOT


TOOLS_ROOT = BACKEND_ROOT / "tools"
UNAVAILABLE: set[str] = set()
REQUIRED_FIELDS = ("id", "name", "version", "type", "provides")


def list_tool_manifests() -> list[dict[str, Any]]:
    """Read tool manifests without importing tool code.

    The registry stays metadata-only so the platform can discover tools without
    importing or starting business runtime code.
    """
    tools: list[dict[str, Any]] = []
    if not TOOLS_ROOT.exists():
        return tools

    for manifest_path in sorted(TOOLS_ROOT.glob("*/manifest.json")):
        try:
            info = manifest_path.stat()
        except OSError:
            continue
        # Never share mutable manifests or the runtime disable list between callers.
        tools.append(deepcopy(_read_manifest(manifest_path, info.st_mtime_ns, info.st_size, info.st_ino)))
    for tool in tools:
        if tool.get("id") in UNAVAILABLE:
            tool.update(registryStatus="unavailable", enabled=False)
    return tools


@lru_cache(maxsize=128)
def _read_manifest(path: Path, mtime_ns: int, size: int, inode: int):
    return load_tool_manifest(path)


def registered_tools():
    return [m for m in list_tool_manifests() if m["registryStatus"] == "valid"]


def installed_module_ids() -> set[str]:
    """Persisted configuration is not proof that a provider is still installed."""
    from .default_modules import default_modules

    ids = {m["id"] for m in default_modules()} | {m["id"] for m in registered_tools()}
    return ids - UNAVAILABLE


def load_tool_manifest(manifest_path: Path) -> dict[str, Any]:
    tool_dir = manifest_path.parent
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("manifest must be an object")
        problems = validate_manifest(manifest)
        status = "valid" if not problems else "invalid"
    except Exception as exc:
        manifest = {}
        problems = [str(exc)]
        status = "invalid"

    if problems:
        # Malformed values must never reach dispatchers or the admin renderer.
        manifest = {}
    manifest.setdefault("id", tool_dir.name)
    manifest.setdefault("name", tool_dir.name)
    manifest.setdefault("version", "0.0.0")
    manifest.setdefault("type", "unknown")
    manifest.setdefault("enabled", False)
    manifest.setdefault("provides", [])
    manifest.setdefault("uses", [])
    manifest["path"] = "tools/" + tool_dir.name
    manifest["registryStatus"] = status
    manifest["registryProblems"] = problems
    return manifest


def validate_manifest(manifest: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    for field in REQUIRED_FIELDS:
        if field not in manifest:
            problems.append(f"missing required field: {field}")

    for field in ("id", "name", "version", "type"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            problems.append(f"{field} must be a non-empty string")
    if "enabled" in manifest and type(manifest["enabled"]) is not bool:
        problems.append("enabled must be a boolean")
    for list_field in ("provides", "uses", "workflowIds"):
        if list_field in manifest and not isinstance(manifest[list_field], list):
            problems.append(f"{list_field} must be a list")

    if "configSchema" in manifest and not isinstance(manifest["configSchema"], dict):
        problems.append("configSchema must be an object")

    if "entrypoints" in manifest and not isinstance(manifest["entrypoints"], dict):
        problems.append("entrypoints must be an object")

    if "workflows" in manifest and not isinstance(manifest["workflows"], dict):
        problems.append("workflows must be an object")

    if "capabilityEntrypoints" in manifest and not isinstance(manifest["capabilityEntrypoints"], dict):
        problems.append("capabilityEntrypoints must be an object")

    return problems
