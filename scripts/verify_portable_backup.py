"""Exercise the PowerShell backup scripts with disposable Docker projects only."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--helper-image", default="plan-backend:latest", help="An already built local backend image")
    parser.add_argument("--qdrant-image", default="qdrant/qdrant:v1.15.5")
    parser.add_argument("--output", type=Path, default=Path(".codex_review_resume/portable-backup-validation.json"))
    args = parser.parse_args()
    powershell = shutil.which("pwsh")
    if not powershell:
        parser.error("PowerShell 7 (pwsh) is required")
    root = Path(__file__).resolve().parents[1]
    scratch = Path(tempfile.mkdtemp(prefix="plan-backup-check-"))
    source = f"plan-dr-{uuid.uuid4().hex[:10]}-source"
    restored = source.removesuffix("-source") + "-restored"
    volumes = ("backend_data", "backend_storage", "backend_uploads", "qdrant_data")
    environment = os.environ.copy()
    for key in ("COMPOSE_PROJECT_NAME", "COMPOSE_PROFILES", "COMPOSE_PATH_SEPARATOR"):
        environment.pop(key, None)
    environment["COMPOSE_FILE"] = str(scratch / "compose.json")
    environment["COMPOSE_ENV_FILES"] = str(scratch / ".env")
    report = {"created_at": datetime.now(timezone.utc).isoformat(), "scope": "synthetic isolated cold-volume restore",
              "projects": [source, restored], "checks": {}, "passed": False}

    def run(command, *, check=True):
        result = subprocess.run(command, cwd=scratch, env=environment, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=180)
        if check and result.returncode:
            raise RuntimeError(f"Command failed ({command[0]}): {result.stdout}\n{result.stderr}")
        return result

    def compose(project, *arguments, check=True):
        if project not in {source, restored}:
            raise ValueError("Refusing a non-test Docker project")
        return run(["docker", "compose", "-p", project, *arguments], check=check)

    def helper(project, code):
        mounts = []
        for volume, target in (("backend_data", "data"), ("backend_storage", "storage"), ("backend_uploads", "uploads")):
            mounts.extend(["--mount", f"type=volume,source={project}_{volume},target=/case/{target}"])
        return run(["docker", "run", "--rm", "--pull=never", "--workdir", "/validation-code", *mounts,
                    "--mount", f"type=bind,source={root / 'backend'},target=/validation-code,readonly",
                    "--env", "PYTHONPATH=/validation-code", "--env", "PLAN_DATA_DIR=/case/data",
                    "--env", "PLAN_STORAGE_DIR=/case/storage", args.helper_image, "python", "-c", code]).stdout

    @contextmanager
    def client_for(project):
        address = compose(project, "port", "qdrant", "6333").stdout.strip()
        client = httpx.Client(base_url=f"http://{address}", timeout=30, trust_env=False)
        try:
            for _ in range(40):
                try:
                    response = client.get("/readyz")
                    if response.status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.25)
            else:
                raise RuntimeError("Test Qdrant did not become ready")
            yield client
        finally:
            client.close()

    try:
        report["base_commit"] = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
        report["script_sha256"] = {name: hashlib.sha256((root / "scripts" / name).read_bytes()).hexdigest()
                                   for name in ("verify_portable_backup.py", "export-portable-backup.ps1", "import-portable-backup.ps1")}
        report["images"] = {}
        for image in (args.helper_image, args.qdrant_image):
            report["images"][image] = run(["docker", "image", "inspect", image, "--format", "{{.Id}}"]).stdout.strip()
        (scratch / "scripts").mkdir()
        for name in ("export-portable-backup.ps1", "import-portable-backup.ps1"):
            shutil.copy2(root / "scripts" / name, scratch / "scripts" / name)
        (scratch / ".env").write_text("SYNTHETIC_RESTORE_CHECK=true\n", encoding="utf-8")
        config = {"services": {"qdrant": {"image": args.qdrant_image, "pull_policy": "never",
                  "ports": ["127.0.0.1::6333"], "volumes": ["qdrant_data:/qdrant/storage"]}},
                  "volumes": {name: {} for name in volumes}}
        (scratch / "compose.json").write_text(json.dumps(config), encoding="utf-8")
        for name in volumes:
            run(["docker", "volume", "create", f"{source}_{name}"])
        compose(source, "up", "-d", "--pull", "never")
        seeded = json.loads(helper(source, """
import json
from pathlib import Path
from app import database
from tools.knowledge_base import service
database.init_db()
with database.get_conn() as conn:
    kb = service.create_knowledge_base(conn, 'synthetic restore')
    doc = service.save_document(conn, kb['id'], 'policy.txt', 'text/plain', b'synthetic evidence')
    conn.execute("UPDATE knowledge_bases SET vector_collection='test_restore' WHERE id=?", (kb['id'],))
    conn.execute("UPDATE knowledge_documents SET status='ready', chunk_count=1, active_index_version=7 WHERE id=?", (doc['id'],))
    service.replace_chunk_records(conn, kb['id'], doc['id'], [{'index': 0, 'page': 1, 'text': 'synthetic evidence'}])
Path('/case/uploads/marker.txt').write_text('synthetic upload', encoding='utf-8')
print(json.dumps({'kb_id': kb['id'], 'document_id': doc['id']}))
"""))
        with client_for(source) as client:
            response = client.put("/collections/test_restore", json={"vectors": {"size": 3, "distance": "Cosine"}})
            response.raise_for_status()
            payload = {"knowledge_base_id": seeded["kb_id"], "document_id": seeded["document_id"],
                       "index_version": 7, "filename": "policy.txt", "page": 1, "chunk_index": 0, "text": "synthetic evidence"}
            response = client.put("/collections/test_restore/points?wait=true", json={"points": [
                {"id": str(uuid.uuid4()), "vector": [1., 0., 0.], "payload": payload}]})
            response.raise_for_status()
        started = time.perf_counter()
        run([powershell, "-NoProfile", "-File", str(scratch / "scripts/export-portable-backup.ps1"),
             "-ProjectName", source, "-OutputDirectory", str(scratch / "backups"), "-HelperImage", args.helper_image])
        report["export_seconds"] = round(time.perf_counter() - started, 3)
        assert compose(source, "ps", "--services", "--status", "running").stdout.strip() == "qdrant"
        report["checks"]["source_restarted_after_export"] = True
        backups = list((scratch / "backups").glob("*.zip"))
        assert len(backups) == 1
        report["backup_sha256"] = hashlib.sha256(backups[0].read_bytes()).hexdigest()
        started = time.perf_counter()
        run([powershell, "-NoProfile", "-File", str(scratch / "scripts/import-portable-backup.ps1"),
             "-BackupFile", str(backups[0]), "-ProjectName", restored, "-HelperImage", args.helper_image, "-Force", "-SkipStart"])
        compose(restored, "up", "-d", "--pull", "never")
        verified = json.loads(helper(restored, """
import json
from pathlib import Path
from app import database
with database.get_conn() as conn:
    assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    doc = conn.execute('SELECT * FROM knowledge_documents').fetchone()
    assert doc['active_index_version'] == 7 and doc['chunk_count'] == 1
    assert Path(doc['storage_path']).read_bytes() == b'synthetic evidence'
    assert conn.execute('SELECT content FROM knowledge_chunks').fetchone()[0] == 'synthetic evidence'
    assert Path('/case/uploads/marker.txt').read_text(encoding='utf-8') == 'synthetic upload'
    print(json.dumps({'kb_id': doc['knowledge_base_id'], 'document_id': doc['id']}))
"""))
        assert verified == seeded
        with client_for(restored) as client:
            response = client.post("/collections/test_restore/points/search", json={
                "vector": [1., 0., 0.], "limit": 1, "with_payload": True,
                "filter": {"must": [{"key": "index_version", "match": {"value": 7}}]}})
            response.raise_for_status()
            assert response.json()["result"][0]["payload"] == payload
        report["restore_and_verify_seconds"] = round(time.perf_counter() - started, 3)
        report["checks"].update(sqlite_integrity=True, active_version_and_chunks=True, knowledge_file=True,
                                 uploads=True, qdrant_payload=True, synthetic_environment=(scratch / ".env").read_text().strip() == "SYNTHETIC_RESTORE_CHECK=true")
        report["passed"] = all(report["checks"].values())
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        cleanup = []
        for project in (source, restored):
            cleanup.append(compose(project, "down", "--volumes", "--remove-orphans", check=False).returncode == 0)
            # Volumes unused by the minimal Compose file may need explicit removal.
            for name in volumes:
                volume = f"{project}_{name}"
                if run(["docker", "volume", "inspect", volume], check=False).returncode == 0:
                    cleanup.append(run(["docker", "volume", "rm", volume], check=False).returncode == 0)
        report["cleanup_passed"] = all(cleanup)
        # Keep the isolated scratch directory and synthetic ZIP for diagnosis;
        # it contains no real configuration, documents or credentials.
        report["scratch"] = str(scratch)
        output = args.output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] and report["cleanup_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
