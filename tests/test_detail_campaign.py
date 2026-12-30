import base64
import io
import json

import pytest
from fastapi import HTTPException
from PIL import Image

from app import agent_actions, manual_jobs
from app.catalog import actor, save
from app.routers import product
from tools.product_main_image import detail, workflow
from tools.product_main_image.layout import HAIR, check_plan


def test_approved_copy_keeps_exact_prompt_and_reference_order():
    prompt = "标题「发根清爽，发尾柔顺」\n只排印指定卖点"
    plan = {"pages": [{}, {"approved_prompt": prompt}]}
    actual, inputs = detail.compose(
        {"product_image": "product"}, plan, 1, ["ref1", "ref2"], "master"
    )
    assert actual == prompt
    assert inputs == ["product", "ref2", "master"]


def test_layout_survives_conflicting_scene_and_checks_slots():
    pages = [
        dict(
            title="轻盈", copy="", scene="凝露", labels=[dict(text="轻") for _ in slots]
        )
        for _, _, slots in HAIR
    ]
    plan = dict(layout="haircare", pages=pages)
    check_plan(plan, "")
    assert "瓶顶朝左上" in pages[1]["scene"]
    assert "四行" in pages[2]["scene"]
    assert "乌黑" in pages[5]["scene"] and pages[5]["labels"][1]["position"] == "右中"
    pages[2]["labels"].pop()
    with pytest.raises(ValueError, match="第3屏"):
        check_plan(plan, "")


@pytest.mark.parametrize("phrase", ["高浓度", "对症下药", "96小时", "99.8%"])
def test_claim_guard(phrase):
    with pytest.raises(ValueError, match="未提交生图"):
        check_plan({"pages": [dict(title=phrase, copy="", labels=[])]}, "洗发水")


def test_remove_unsupported_audience_from_subtitle():
    page = dict(title="轻盈", copy="适合敏感发质", labels=[])
    check_plan({"pages": [page]}, "适合细软易油发质")
    assert page["copy"] == ""


def test_selected_planner_and_positioned_copy(monkeypatch):
    cfg = {"model": "default"}
    monkeypatch.setattr(detail, "get_model_profile_config", lambda *_: cfg)

    def plan(*args):
        assert args[7]["model"] == "Qwen/Qwen3.8-27B"
        return json.dumps(
            {
                "style": "blue",
                "pages": [
                    {
                        "title": "净",
                        "copy": "",
                        "scene": "water",
                        "labels": [{"position": "左上", "text": "轻｜发根轻盈"}],
                    }
                ],
            }
        )

    monkeypatch.setattr(detail, "run_model_text_step", plan)
    task = dict(
        id="id",
        product_name="x",
        product_category="c",
        prompt="",
        product_image="photo",
    )
    data = dict(planner="Qwen/Qwen3.8-27B", concept=True, pages=[{}])
    detail.brief(None, "run", task, data, [])
    prompt, images = detail.compose(task, data, 0, [], None)
    assert "左上排印「轻｜发根轻盈」" in prompt and "虚拟产品" in prompt
    assert images == ["photo"] and cfg == {"model": "default"}


@pytest.fixture
def campaign(temp_db, monkeypatch):
    calls = []
    out = io.BytesIO()
    Image.new("RGB", (32, 64), "#1b3858").save(out, "PNG")
    photo = "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()
    config = {"apiKey": "stub", "baseUrl": "https://example.invalid", "model": "test"}
    monkeypatch.setattr(agent_actions, "image_provider", lambda c: ("live", "test"))
    monkeypatch.setattr(detail, "get_model_profile_config", lambda *a: config)
    monkeypatch.setattr(detail, "get_capability_config", lambda *a: config)

    def generate(conn, capability, **kwargs):
        assert not conn.in_transaction
        calls.append(capability)
        if capability == "image.describe":
            assert len(kwargs["images"]) == 2
            return json.dumps(
                {
                    "style": "blue",
                    "pages": [
                        {"title": str(i), "copy": "text", "scene": "blue"}
                        for i in range(3)
                    ],
                }
            )
        assert (
            kwargs["aspect_ratio"] == "1:2" and kwargs["config"]["resolution"] == "1k"
        )
        assert len(kwargs["reference_images"]) == (2 if len(calls) == 2 else 3)
        if len(calls) == 3:
            raise ValueError("transient")
        path = temp_db.STORAGE_DIR / f"panel-{len(calls)}.png"
        path.write_bytes(out.getvalue())
        return {"source": "api", "path": str(path)}

    monkeypatch.setattr(workflow, "call_capability", generate)
    task = product.create_detail(
        product.DetailRequest(
            product_name="test", product_image=photo, references=[photo], count=3
        )
    )
    return task["task_id"], calls


def test_one_record_parallel_queue_and_retry(temp_db, campaign):
    tid, calls = campaign
    with temp_db.get_conn() as conn:
        main = workflow.create_product_task(conn, "existing", prompt="test")
    assert manual_jobs.process_next_job()
    with temp_db.get_conn() as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM task_queue WHERE status='pending'"
            ).fetchone()[0]
            == 2
        )
    for op in (
        product.delete_main_image_task,
        product.rerun_main_image,
        product.retry_detail,
    ):
        with pytest.raises(HTTPException) as exc:
            op(tid)
        assert exc.value.status_code == 409
    assert manual_jobs.process_next_job() and manual_jobs.process_next_job()
    records = product.get_product_tasks()
    assert len(records) == 2
    assert not any(
        "product_image" in row or "reference_image" in row for row in records
    )
    record = next(t for t in records if t["id"] == tid)
    assert record["main_image_status"] == "partial_success"
    assert [p["title"] for p in record["detail"]["pages"]] == ["0", "1", "2"]
    before = [p.get("url") for p in record["detail"]["pages"]]
    assert before.count(None) == 1
    product.retry_detail(tid)
    assert manual_jobs.process_next_job()
    assert not manual_jobs.process_next_job()
    assert calls.count("image.describe") == 1 and calls.count("image.generate") == 4
    with temp_db.get_conn() as conn:
        ready = workflow.product_task_dict(conn, tid, False)
    assert ready["main_image_status"] == "success"
    assert all(
        p["url"] and (not url or url == p["url"])
        for p, url in zip(ready["detail"]["pages"], before)
    )
    product.retry_detail(tid, panel=2)
    assert manual_jobs.process_next_job()
    assert calls.count("image.generate") == 5
    assert product.delete_main_image_task(tid)["deleted_assets"] == 4
    assert [t["id"] for t in product.get_product_tasks()] == [main["id"]]


def test_campaign_isolation_and_cancel(temp_db, campaign):
    tid, _ = campaign
    with temp_db.get_conn() as conn:
        save(conn, "product-owner." + tid, ["owner", "commerce"])
        conn.execute("UPDATE task_queue SET status='skipped' WHERE status='pending'")
    assert product.get_product_tasks()[0]["main_image_status"] == "failed"
    token = actor.set(("other", "commerce"))
    try:
        assert product.get_product_tasks() == []
        for op in (product.delete_main_image_task, product.retry_detail):
            with pytest.raises(HTTPException) as exc:
                op(tid)
            assert exc.value.status_code == 403
    finally:
        actor.reset(token)
