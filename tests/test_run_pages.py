from test_agent_center import setup
from app.catalog import save
from app.database import get_conn
from app.task_queue import enqueue_task


def test_run_pages(temp_db, monkeypatch):
    _, users = setup(monkeypatch, temp_db)
    client = users["commerce"]
    job = client.post(
        "/api/product-tasks/main-image", json={"product_name": "虚拟样品"}
    ).json()["job_id"]
    uid = client.get("/api/auth/me").json()["id"]
    with get_conn() as c:
        workflow = c.execute(
            "SELECT workflow_id FROM task_queue WHERE id=?", (job,)
        ).fetchone()[0]
        for n in range(102):
            key = enqueue_task(
                c,
                source="admin",
                source_key=f"test-{n}",
                workflow_id=workflow,
                payload={},
            )["id"]
            if n != 101:
                save(c, "owner." + key, [uid, "commerce"])
        c.execute(
            "UPDATE task_queue SET created_at='2026-01-01' WHERE workflow_id=?",
            (workflow,),
        )
        c.execute("UPDATE task_queue SET status='paused' WHERE id=?", (job,))
    url = "/api/auth/my-runs"
    assert len(client.get(url).json()) == 100
    first = client.get(url, params={"page": True}).json()
    second = client.get(url, params={"page": True, **first["next"]}).json()
    assert len({r["id"] for r in first["items"] + second["items"]}) == 102
    assert not second["next"]
    assert (
        client.get(
            url, params={"status": "paused", "query": first["items"][0]["name"]}
        ).json()[0]["id"]
        == job
    )
    assert client.get(url, params={"before": "2026"}).status_code == 422
    assert (
        not users["hr"].get(url, params={"page": True, **first["next"]}).json()["items"]
    )
