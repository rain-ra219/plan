"""Run checks in a fresh source copy, excluding runtime data and credentials."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--qdrant-url", help="Opt in to a dedicated test Qdrant service; never use a business instance")
parser.add_argument("--output", type=Path, default=root / ".codex_review_resume/implementation-validation.json")
args = parser.parse_args()
if args.qdrant_url:
    endpoint = urlsplit(args.qdrant_url)
    if endpoint.scheme not in {"http", "https"} or not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
        parser.error("--qdrant-url must be an HTTP(S) service URL without credentials, query or fragment")
scratch = Path(tempfile.mkdtemp(prefix="plan-clean-check-"))
for relative in ("backend/app", "backend/tools", "tests", "scripts", "erp_mcp", "public_retail", "evals"):
    shutil.copytree(root / relative, scratch / relative, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
shutil.copy2(root / "pytest.ini", scratch / "pytest.ini")
environment = os.environ.copy()
environment.pop("RUN_QDRANT_TEST", None)
environment.pop("QDRANT_TEST_URL", None)
if args.qdrant_url:
    environment.update(RUN_QDRANT_TEST="1", QDRANT_TEST_URL=args.qdrant_url.rstrip("/"))
commands = [
    [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--basetemp", str(scratch / "pytest-temp")],
    [sys.executable, "-m", "ruff", "check", "backend", "tests", "scripts", "public_retail", "--select", "F"],
    [sys.executable, "-m", "compileall", "-q", "backend", "erp_mcp", "public_retail"],
    [sys.executable, "-X", "utf8", "scripts/evaluate_rag.py", "--split", "test"],
]
results = []
for command in commands:
    started = time.perf_counter()
    result = subprocess.run(command, cwd=scratch, env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(result.stdout)
    print(result.stderr)
    results.append({"command": command[1:], "exit_code": result.returncode, "duration_seconds": round(time.perf_counter() - started, 3), "stdout": result.stdout, "stderr": result.stderr})
revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True)
source_hashes = {path.relative_to(scratch).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in sorted(scratch.rglob("*.py")) if "__pycache__" not in path.parts and "pytest-temp" not in path.parts}
output = args.output.resolve()
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps({"created_at": datetime.now(timezone.utc).isoformat(), "base_commit": revision.stdout.strip(),
                             "python": sys.version, "qdrant_url": args.qdrant_url, "scratch": str(scratch),
                             "source_sha256": source_hashes, "checks": results}, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"Validation report: {output}")
raise SystemExit(1 if any(item["exit_code"] for item in results) else 0)
