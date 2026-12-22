"""Exercise throwaway PostgreSQL and Redis services using local Docker images."""
import os
from pathlib import Path
import secrets
import subprocess
import uuid


ROOT = Path(__file__).resolve().parents[1]
SQL = """
BEGIN;
CREATE TEMP TABLE archive (code text, spec text, PRIMARY KEY(code, spec));
INSERT INTO archive VALUES ('001','A'), ('001','B');
SAVEPOINT revision;
DELETE FROM archive WHERE spec='B';
ROLLBACK TO revision;
DO $$
BEGIN
    IF (SELECT count(*) FROM archive WHERE code='001') <> 2 THEN
        RAISE EXCEPTION 'identity or rollback mismatch';
    END IF;
END $$;
CREATE TEMP TABLE queue (id int PRIMARY KEY, state text);
INSERT INTO queue VALUES (1, 'ready');
WITH item AS (
    SELECT id FROM queue WHERE state='ready' ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED
)
UPDATE queue SET state='running' FROM item WHERE queue.id=item.id;
DO $$
BEGIN
    IF (SELECT count(*) FROM queue WHERE state='running') <> 1 THEN
        RAISE EXCEPTION 'queue claim failed';
    END IF;
END $$;
ROLLBACK;
"""


def main():
    project = "planlab-" + uuid.uuid4().hex[:12]
    env = {**os.environ, "PLAN_LAB_PASSWORD": secrets.token_urlsafe(32)}
    command = ["docker", "compose", "--env-file", os.devnull, "-p", project,
               "-f", str(ROOT / "compose.rehearsal.yaml")]

    def compose(*args, data=None):
        return subprocess.run([*command, *args], input=data, text=True, check=True,
                              stdout=subprocess.PIPE, env=env, timeout=300).stdout.strip()

    def redis(*args):
        return compose("exec", "-T", "redis", "redis-cli", "--raw", *args)

    compose("config", "--quiet")
    try:
        compose("up", "-d", "--pull", "never", "--wait", "--wait-timeout", "200")
        compose("exec", "-T", "postgres", "psql", "-X", "-v", "ON_ERROR_STOP=1",
                "-U", "postgres", "-d", "plan_lab", data=SQL)
        print("PostgreSQL passed: text IDs, multiple specs, savepoint rollback, queue claim")
        if redis("SET", "lab:lease", "a", "NX", "EX", "60") != "OK":
            raise RuntimeError("lease acquisition failed")
        if redis("SET", "lab:lease", "b", "NX", "EX", "60") or redis("GET", "lab:lease") != "a":
            raise RuntimeError("duplicate lease")
        if not 0 < int(redis("TTL", "lab:lease")) <= 60:
            raise RuntimeError("lease has no expiry")
        print("Redis passed: conditional lease and expiry")
    finally:
        compose("down", "--volumes", "--timeout", "5")


if __name__ == "__main__":
    main()
