"""Run checks in a fresh source copy, excluding runtime data and credentials."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
scratch = Path(tempfile.mkdtemp(prefix="plan-clean-check-"))
for relative in ("backend/app", "backend/tools", "tests", "scripts", "erp_mcp", "evals"):
    shutil.copytree(root / relative, scratch / relative, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
shutil.copy2(root / "pytest.ini", scratch / "pytest.ini")
environment = os.environ.copy()
environment.pop("RUN_QDRANT_TEST", None)
commands = [
    [sys.executable, "-m", "pytest", "-q", "--basetemp", str(scratch / "pytest-temp")],
    [sys.executable, "-m", "ruff", "check", "backend", "tests", "scripts", "--select", "F"],
    [sys.executable, "-m", "compileall", "-q", "backend", "erp_mcp"],
    [sys.executable, "-X", "utf8", "scripts/evaluate_rag.py", "--split", "test"],
]
results = []
for command in commands:
    result = subprocess.run(command, cwd=scratch, env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(result.stdout)
    print(result.stderr)
    results.append({"command": command[1:], "exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
output = root / ".codex_review_resume/implementation-validation.json"
output.parent.mkdir(exist_ok=True)
output.write_text(json.dumps({"scratch": str(scratch), "checks": results}, ensure_ascii=False, indent=2), encoding="utf-8")
raise SystemExit(1 if any(item["exit_code"] for item in results) else 0)
