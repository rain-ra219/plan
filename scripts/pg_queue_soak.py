"""Synthetic PostgreSQL queue soak. No workflows or model requests are executed."""
import json
import multiprocessing as mp
import os
from pathlib import Path
import statistics
import tempfile
import time
from uuid import uuid4

from app import database as db
from app import task_queue as q
from app.pg_migration import migrate
from app.pg_runtime import Session, connect

LANES = ["product-main-image", "lead-import-to-feishu", "xhs-weekly-report"]


def worker(args):
    number, finish = args
    with connect() as pg:
        c = Session(pg)
        samples = []
        while time.monotonic() < finish:
            started = time.monotonic()
            with c:
                task = q.claim_next_task(c, source="soak")
            if not task:
                time.sleep(.04)
                continue
            latency = time.monotonic() - started
            time.sleep(.10)
            with c:
                q.complete_task(c, task["id"], status="success", lease_owner=task["lease_owner"])
                pg.execute("INSERT INTO seen(id,worker,seconds,lane) VALUES(%s,%s,%s,%s)",
                           (task["id"], number, latency, task["workflow_id"]))
                enqueue(c, task["workflow_id"])
            samples.append(latency)
        return len(samples)


def enqueue(c, lane):
    return q.enqueue_task(c, source="soak", source_key="soak-" + uuid4().hex, workflow_id=lane, payload={})


def main():
    if os.getenv("PLAN_BUSINESS_DB") != "plan_capacity" or os.getenv("PLAN_TEST_ISOLATED") != "yes":
        raise RuntimeError("Only a new, disposable plan_capacity database may be used")
    os.environ.update(PLAN_DATABASE="sqlite", TASK_QUEUE_TOTAL_CONCURRENCY="3")
    with tempfile.TemporaryDirectory() as folder:
        db.DATA_DIR = Path(folder)
        db.DB_PATH = db.DATA_DIR / "fixture.db"
        db.UPLOAD_DIR = db.DATA_DIR / "uploads"
        db.init_db()
        migrate(db.DB_PATH, apply=True)
    os.environ["PLAN_DATABASE"] = "postgres"
    with db.get_conn() as c:
        c.execute("CREATE TABLE seen(id text primary key,worker int, seconds float8,lane text)")
        for lane in LANES:
            for _ in range(12):
                enqueue(c, lane)
        order = []
        for _ in range(9):
            task = q.claim_next_task(c, source="soak")
            order.append(task["workflow_id"])
            q.complete_task(c, task["id"], status="success", lease_owner=task["lease_owner"])
            enqueue(c, task["workflow_id"])
        assert order == LANES * 3, order
        print("rotation verified", flush=True)
    duration = int(os.getenv("SOAK_SECONDS", "900"))
    started = time.monotonic()
    peak = 0
    with mp.get_context("spawn").Pool(4) as pool:
        pending = pool.map_async(worker, [(i, started + duration) for i in range(4)])
        with connect() as pg:
            last = started
            while not pending.ready():
                active = pg.execute("SELECT count(*) FROM task_queue WHERE status='running'").fetchone()[0]
                assert active <= 3
                peak = max(active, peak)
                if time.monotonic() - last >= 30:
                    print("elapsed", round(time.monotonic()-started), "completed",
                          pg.execute("SELECT count(*) FROM seen").fetchone()[0], "peak", peak, flush=True)
                    last = time.monotonic()
                time.sleep(.15)
            workers = pending.get()
            assert min(workers) > 0
            claims = [r[0] * 1000 for r in pg.execute("SELECT seconds FROM seen")]
            lanes = dict(pg.execute("SELECT lane,count(*) FROM seen GROUP BY lane").fetchall())
            assert set(lanes) == set(LANES)
            assert sum(workers) == len(claims)
            assert pg.execute("SELECT count(*) FROM task_queue WHERE status='success'").fetchone()[0] == len(claims)+9
            assert not pg.execute("SELECT 1 FROM task_queue WHERE status IN ('running','failed') OR attempt_count>1").fetchone()
    print(json.dumps(dict(elapsed_s=round(time.monotonic()-started,1), workers=workers, lanes=lanes,
                          completed=len(claims), peak=peak, claim_p95_ms=round(statistics.quantiles(claims,n=100)[94],2))))


if __name__ == "__main__":
    main()
