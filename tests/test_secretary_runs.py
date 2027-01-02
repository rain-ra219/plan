import io
import time
import zipfile
from datetime import datetime, timedelta, timezone

from app import secretary_runs as runs, secretary_files as files, work_items as work
from app.catalog import load
from app.database import get_conn
from test_work_items import PATH, setup, lookup, create

ROOT = "/api/auth/secretary"


def preview(client, order):
    result = client.post(ROOT + "/runs", json=order)
    result.raise_for_status()
    return dict(order, expected=result.json()["preview"], consent=True)


def configure(monkeypatch):
    monkeypatch.setattr(
        work, "ai_config", lambda *_: ("", dict(model="local", profileId="test"))
    )

    def local(text, **kwargs):
        if "actions" in kwargs["system"]:
            return '{"objective":"计划","actions":["整理"],"risks":[]}'
        return "测试成稿，300 mL"

    monkeypatch.setattr(runs, "generate_text", local)


def test_schedule_consent_duplicate_cancel_and_template(monkeypatch, temp_db):
    admin, boss, *_ = setup(monkeypatch, temp_db)
    configure(monkeypatch)
    pref = ROOT + "/preference"
    admin.post(
        pref, json=dict(mode="writing", action="save", rule="限三点")
    ).raise_for_status()
    assert not boss.get(ROOT + "/desk").json()["templates"]["writing"]
    item = dict(
        nonce="scheduled-job-01",
        goal="起草介绍",
        start=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
    )
    order = preview(admin, item)
    assert order["expected"]["refs"]["个人模板"] == "限三点"
    assert (
        admin.post(ROOT + "/runs", json=dict(order, consent=False)).status_code == 403
    )
    for _ in range(2):
        admin.post(ROOT + "/runs", json=order).raise_for_status()
    assert len(admin.get(ROOT + "/desk").json()["runs"]) == 1 and not runs.claim()
    assert (
        boss.post(
            ROOT + "/runs/" + item["nonce"], json=dict(action="cancel")
        ).status_code
        == 404
    )
    admin.post(
        ROOT + "/runs/" + item["nonce"], json=dict(action="cancel")
    ).raise_for_status()
    assert not runs.claim()
    admin.post(pref, json=dict(mode="writing", action="delete")).raise_for_status()
    assert (
        "个人模板"
        not in preview(admin, dict(item, nonce="scheduled-job-02"))["expected"]["refs"]
    )


def test_claim_parallel_branch_recovery_and_no_blind_retry():
    r = dict(
        steps={
            k: dict(status="waiting")
            for k in ("plan", "copy", "hero", "detail", "review")
        }
    )
    assert list(runs.ready(r, 100)) == ["plan"]
    r["steps"]["plan"]["status"] = "done"
    assert list(runs.ready(r, 100)) == ["copy", "hero"]
    r["steps"]["copy"].update(status="running", lease=80)
    r["steps"]["hero"].update(status="running", lease=80, next=90, providerId="old-job")
    assert list(runs.ready(r, 100)) == ["hero"]
    assert r["steps"]["copy"]["status"] == "failed"
    assert r["steps"]["hero"]["status"] == "polling"
    r["steps"]["hero"]["status"] = "done"
    assert list(runs.ready(r, 101)) == ["detail"]


def test_original_task_and_private_files(monkeypatch, temp_db):
    admin, boss, lead, staff, other, ids = setup(monkeypatch, temp_db)
    configure(monkeypatch)
    key = create(boss, ids["staff"], ids["boss"]).json()["id"]
    order = preview(staff, dict(goal="整理资料", task=key, nonce="staff-order-01234"))
    staff.post(ROOT + "/runs", json=order).raise_for_status()
    for step in ("plan", "copy", "review"):
        run, k = runs.claim()
        assert k == step
        runs.execute(run, k)
    assert not runs.claim()
    data = staff.get(ROOT + "/desk").json()
    original = data["files"][0]
    assert original["name"].endswith(".docx")
    assert lookup(staff, key)["draft"]["text"] == "测试成稿，300 mL"
    assert "测试成稿" not in boss.get(PATH).text
    for viewer in [admin, boss, other, lead]:
        assert viewer.get(ROOT + "/files/" + original["id"]).status_code == 404
        assert not viewer.get(ROOT + "/desk").json()["runs"]
    staff.post(
        ROOT + "/runs/" + run["id"] + "/revise", json=dict(text="复核结果")
    ).raise_for_status()
    item = lookup(staff, key)
    assert len(item["history"]) == 2 and item["draft"]["text"] == "复核结果"
    extra = staff.post(ROOT + "/files", files={"file": ("test.txt", b"studio")}).json()
    staff.post(
        PATH + "/" + key + "/submit",
        data=dict(
            confirmed=True,
            revision=item["revision"],
            privateFiles=[original["id"], extra["id"]],
        ),
    ).raise_for_status()
    staff.delete(ROOT + "/files/" + extra["id"]).raise_for_status()
    assert staff.get(ROOT + "/files/" + extra["id"]).status_code == 404
    body = boss.get(PATH + "/" + key + "/file/1").content
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        assert archive.testzip() is None and archive.read("02-test.txt") == b"studio"
    with get_conn() as db:
        row = load(db, "privatefile." + original["id"], {})
        row["expires"] = 0
        files.save(db, "privatefile." + original["id"], row)
    assert staff.get(ROOT + "/files/" + original["id"]).status_code == 404
    work.purge()
    with get_conn() as db:
        assert not load(db, "privatebody." + original["id"], None)
    assert boss.get(PATH + "/" + key + "/file/1").content == body


def test_meeting_visibility_and_idempotent_publication(monkeypatch, temp_db):
    admin, boss, lead, staff, other, ids = setup(monkeypatch, temp_db)
    configure(monkeypatch)
    monkeypatch.setattr(
        runs,
        "generate_text",
        lambda *_args, **_kwargs: (
            '{"summary":"议题","decisions":["新包装"],"actions":[{"title":"校验","quote":"核对包装"},{"title":"补交","quote":"没有这句话"}]}'
        ),
    )
    order = preview(
        boss,
        dict(
            goal="会议纪要",
            mode="meeting",
            material="核对包装。私人发言。",
            nonce="meeting-order-01",
        ),
    )
    boss.post(ROOT + "/runs", json=order).raise_for_status()
    runs.execute(*runs.claim())
    runs.execute(*runs.claim())
    url = ROOT + "/runs/meeting-order-01/publish"
    action = dict(
        index=1,
        title="检查外观",
        shareMinutes=True,
        assignee=ids["staff"],
        due=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
    )
    data = dict(
        title="评审",
        summary="已核实",
        decisions=["新包装"],
        audience=[],
        actions=[action],
        confirm=True,
    )
    assert boss.post(url, json=data).status_code == 400
    action["index"] = 0
    for _ in range(2):
        boss.post(url, json=data).raise_for_status()
    assert len(staff.get(PATH).json()["items"]) == 1
    assert "私人发言" not in staff.get(ROOT + "/desk").text
    assert len(staff.get(ROOT + "/desk").json()["meetings"]) == 1
    assert not other.get(ROOT + "/desk").json()["meetings"]


def test_reminder_and_unknown_status(monkeypatch, temp_db):
    admin, boss, *_ = setup(monkeypatch, temp_db)
    configure(monkeypatch)
    order = preview(
        admin,
        dict(
            goal="核对文案",
            nonce="reminder-order-01",
            due=(datetime.now(timezone.utc) + timedelta(minutes=45)).isoformat(),
        ),
    )
    admin.post(ROOT + "/runs", json=order).raise_for_status()
    runs.follow_up()
    assert admin.get(PATH + "/brief").json()["commissions"]["unread"] == 1
    assert not boss.get(PATH + "/brief").json()["commissions"]["unread"]
    admin.post(
        ROOT + "/runs/reminder-order-01", json=dict(action="read")
    ).raise_for_status()
    runs.follow_up()
    assert not admin.get(PATH + "/brief").json()["commissions"]["unread"]
    r, key = runs.claim()
    with get_conn() as db:
        r["steps"][key]["lease"] = time.time() - 1
        runs.commit(db, r)
    r, key = runs.claim()
    assert key == "review"
    runs.execute(r, key)
    assert admin.get(ROOT + "/desk").json()["runs"][0]["status"] == "failed"


def test_check_claims_and_length():
    result = runs.check_copy("写约 180 字", "试用后不紧绷", {"产品中心": "300 mL"})
    assert len(result) == 2 and "180" in result[0] and "不紧绷" in result[1]
