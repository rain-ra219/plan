from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import manual_jobs, task_queue
from tools.feishu_intake import listener
from tools.product_main_image import workflow as product_workflow


def queue_product(temp_db, workflow_id="product-main-image"):
    with temp_db.get_conn() as conn:
        product = product_workflow.create_product_task(
            conn, "Synthetic lease test", prompt="synthetic", product_image="synthetic-image"
        )
        job = manual_jobs.submit_job(
            conn, workflow_id, [product["id"]], {"workflow_id": workflow_id},
            product_task_id=product["id"],
        )
    return product["id"], job["job_id"]


def expire_job(temp_db, job_id):
    with temp_db.get_conn() as conn:
        bound = conn.execute("SELECT workflow_run_id FROM task_queue WHERE id=?", (job_id,)).fetchone()
        assert bound["workflow_run_id"]
        conn.execute("UPDATE task_queue SET lease_expires_at='2000-01-01' WHERE id=?", (job_id,))
        task_queue.recover_expired_tasks(conn)


def assert_no_stale_result(temp_db, product_id, job_id):
    with temp_db.get_conn() as conn:
        queued = conn.execute("SELECT status,workflow_run_id FROM task_queue WHERE id=?", (job_id,)).fetchone()
        assert queued["status"] == "failed"
        assert conn.execute("SELECT status FROM workflow_runs WHERE id=?", (queued["workflow_run_id"],)).fetchone()[0] == "failed"
        assert conn.execute("SELECT main_image_status FROM product_tasks WHERE id=?", (product_id,)).fetchone()[0] != "success"
        assert conn.execute("SELECT COUNT(*) FROM generated_assets").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM task_logs").fetchone()[0] == 0


def test_normal_image_job_binds_run_and_saves_result(temp_db, monkeypatch):
    product_id, job_id = queue_product(temp_db)

    def generated(conn, capability, **kwargs):
        assert not conn.in_transaction
        return {"path": "synthetic-image.png", "source": "api"}

    monkeypatch.setattr(product_workflow, "call_capability", generated)
    assert manual_jobs.process_next_job()
    with temp_db.get_conn() as conn:
        queued = conn.execute("SELECT status,workflow_run_id FROM task_queue WHERE id=?", (job_id,)).fetchone()
        assert queued["status"] == "success"
        assert conn.execute("SELECT status FROM workflow_runs WHERE id=?", (queued["workflow_run_id"],)).fetchone()[0] == "success"
        assert conn.execute("SELECT main_image_status FROM product_tasks WHERE id=?", (product_id,)).fetchone()[0] == "success"
        assert conn.execute("SELECT COUNT(*) FROM generated_assets").fetchone()[0] == 1


@pytest.mark.parametrize("provider_fails", [False, True])
def test_expired_image_worker_cannot_publish_or_complete(temp_db, monkeypatch, provider_fails):
    product_id, job_id = queue_product(temp_db)

    def generated(conn, capability, **kwargs):
        assert not conn.in_transaction
        expire_job(temp_db, job_id)
        if provider_fails:
            raise RuntimeError("synthetic provider failure")
        return {"path": "synthetic-image.png", "source": "api"}

    monkeypatch.setattr(product_workflow, "call_capability", generated)
    monkeypatch.setattr(manual_jobs, "complete_task", lambda *a, **kw: pytest.fail("stale worker must not complete"))
    with pytest.raises(task_queue.LeaseLostError):
        manual_jobs.process_next_job()
    assert_no_stale_result(temp_db, product_id, job_id)


def test_expired_description_worker_stops_before_next_paid_step(temp_db, monkeypatch):
    product_id, job_id = queue_product(temp_db, "product-main-detail")
    calls = []
    monkeypatch.setattr(product_workflow, "get_model_profile_config", lambda *a: {
        "apiKey": "synthetic", "baseUrl": "https://synthetic.invalid", "model": "synthetic",
    })

    def described(conn, capability, **kwargs):
        assert not conn.in_transaction
        calls.append(capability)
        expire_job(temp_db, job_id)
        return "Synthetic description"

    monkeypatch.setattr(product_workflow, "call_capability", described)
    with pytest.raises(task_queue.LeaseLostError):
        manual_jobs.process_next_job()
    assert calls == ["image.describe"]
    assert_no_stale_result(temp_db, product_id, job_id)


def test_detail_steps_do_not_hold_write_transaction_across_provider_calls(temp_db, monkeypatch):
    _, job_id = queue_product(temp_db, "product-main-detail")
    calls = []
    monkeypatch.setattr(product_workflow, "get_model_profile_config", lambda *a: {
        "apiKey": "synthetic", "baseUrl": "https://synthetic.invalid", "model": "synthetic",
    })

    def generated(conn, capability, *args, **kwargs):
        assert not conn.in_transaction
        calls.append(capability)
        return {"path": "synthetic-image.png", "source": "api"} if capability == "image.generate" else "Synthetic text"

    monkeypatch.setattr(product_workflow, "call_capability", generated)
    assert manual_jobs.process_next_job()
    assert calls == ["image.describe", "prompt.compose", "image.generate"]
    with temp_db.get_conn() as conn:
        assert conn.execute("SELECT status FROM task_queue WHERE id=?", (job_id,)).fetchone()[0] == "partial_success"


def test_feishu_image_intake_does_not_write_failure_after_lease_loss(temp_db, monkeypatch):
    statuses = []
    config = {
        "workflowId": "product-main-image", "productNameField": "name",
        "productCategoryField": "category", "promptField": "prompt",
        "aspectRatioField": "ratio", "referenceImageField": "reference",
        "processingValue": "running", "failedValue": "failed",
    }
    definition = SimpleNamespace(tool_id="product-main-image", option=lambda *a: False)
    monkeypatch.setattr(listener, "update_product_image_record_status", lambda client, config, record_id, status, *a: statuses.append(status))
    monkeypatch.setattr(listener, "download_reference_image_data_uris", lambda *a: [])
    monkeypatch.setattr(listener, "call_tool_entrypoint", lambda *a, **kw: {"id": "synthetic-product"})
    monkeypatch.setattr(listener, "save_intake_record_result", lambda *a, **kw: pytest.fail("stale worker must not save intake result"))

    def lease_lost(*args, **kwargs):
        raise task_queue.LeaseLostError("synthetic lease loss")

    monkeypatch.setattr(listener, "run_workflow", lease_lost)
    with temp_db.get_conn() as conn, pytest.raises(task_queue.LeaseLostError):
        listener.process_product_image_record(conn, object(), config, "synthetic-intake", {"record_id": "synthetic-record"}, definition)
    assert statuses == ["running"]


def test_feishu_queue_propagates_lease_loss_without_complete_or_retry(temp_db, monkeypatch):
    monkeypatch.setattr(listener, "listener_runtime_config", lambda *a: {"appId": "synthetic", "appSecret": "synthetic"})
    monkeypatch.setattr(listener, "FeishuClient", lambda *a: object())
    monkeypatch.setattr(listener, "complete_task", lambda *a, **kw: pytest.fail("stale worker must not complete"))
    monkeypatch.setattr(listener, "retry_task", lambda *a, **kw: pytest.fail("stale worker must not retry"))

    def lease_lost(*args, **kwargs):
        raise task_queue.LeaseLostError("synthetic lease loss")

    monkeypatch.setattr(listener, "process_intake_record", lease_lost)
    with temp_db.get_conn() as conn:
        listener_id = conn.execute("SELECT id FROM intake_listener_state LIMIT 1").fetchone()[0]
        with pytest.raises(task_queue.LeaseLostError):
            listener.process_queue_task(conn, {
                "id": "synthetic-queue", "listener_id": listener_id, "lease_owner": "synthetic-owner",
                "payload": {}, "attempt_count": 1, "max_attempts": 1,
            })
