import time
from types import SimpleNamespace

import pytest

from app import work_items as work, work_drafts as drafts
from app.catalog import load, save
from app.database import get_conn
from test_secretary import PLAN
from test_work_items import PATH, act, create, lookup, setup


@pytest.fixture
def clock(monkeypatch):
    state = SimpleNamespace(now=time.time())
    monkeypatch.setattr(drafts, "time", SimpleNamespace(time=lambda: state.now))
    monkeypatch.setattr(work, "time", drafts.time)
    return state


def test_cleanup_handles_mixed_settings_and_unreadable_rows(temp_db):
    with get_conn() as db:
        save(db, "draft.commerce", {"expires": 0, "title": "配置"})
        save(db, "draft.finance", None)
        save(db, "draft.assignment-1234.1", dict(expires=0, text="旧版过期"))
        save(db, "workdraft.assignment-1234.2", dict(expires=0, text="新版过期"))
        save(db, "workdraft.assignment-1234.3", None)
        save(db, "draft.assignment-1234.4", dict(expires=time.time()+3600, text="仍在期限内"))
        save(db, "work.assignment-1234", dict(personal=True, expires=0))
        save(db, "work.normal-task-1234", dict(expires=0))
    work.purge()
    with get_conn() as db:
        assert load(db, "draft.commerce", {})["title"] == "配置"
        assert load(db, "draft.finance", "missing") is None
        assert load(db, "draft.assignment-1234.4", {})["text"] == "仍在期限内"
        assert load(db, "work.normal-task-1234", None) == {"expires": 0}
        for key in ["draft.assignment-1234.1", "workdraft.assignment-1234.2", "work.assignment-1234"]:
            assert load(db, key, "gone") == "gone"


def test_history_selection_expiry_and_archive(monkeypatch, temp_db, clock):
    admin, boss, lead, member, other, ids = setup(monkeypatch, temp_db)
    key = create(boss, ids["staff"], ids["boss"]).json()["id"]
    act(member, lookup(member, key), "accept").raise_for_status()
    with get_conn() as db:
        save(db, f"draft.{key}.1", dict(state="ready", expires=clock.now+100, text="原稿"))
    original = lookup(member, key)
    public = lookup(boss, key)
    clock.now += 20
    act(member, original, "edit", text="私密的第二稿").raise_for_status()
    assert act(member, original, "edit", text="并发修改").status_code == 409
    current = lookup(member, key)
    latest, first = current["history"]
    assert latest["number"] == 2 and "text" not in latest
    assert first["expires"] == original["draft"]["expires"]
    url = f"{PATH}/{key}/drafts/{first['id']}"
    assert member.get(url).json()["text"] == "原稿"
    for client in (admin, boss, lead, other):
        assert client.get(url).status_code == 404
        assert "私密的第二稿" not in client.get(PATH).text
        assert act(client, current, "delete_draft", version=first["id"]).status_code in (403, 404)
    act(member, current, "select_draft", version=first["id"]).raise_for_status()
    chosen = lookup(member, key)
    assert chosen["draft"]["state"] == "ready" and chosen["draft"]["text"] == "原稿"
    act(member, chosen, "confirm", version=first["id"], text="原稿").raise_for_status()
    confirmed = lookup(member, key)
    assert confirmed["history"] == current["history"]
    assert lookup(boss, key) == public
    assert "privateRevision" not in lookup(lead, key)
    assert confirmed["revision"] != public["revision"]
    assert member.get(PATH + "/brief").json()["items"][0]["revision"] == confirmed["revision"]
    member.post(f"{PATH}/{key}/submit", data=dict(confirmed=True, includeText=True,
                revision=confirmed["revision"])).raise_for_status()
    assert lookup(boss, key)["versions"][0]["text"] == "原稿"
    assert lookup(boss, key)["revision"] == public["revision"] + 1
    assert "私密的第二稿" not in boss.get(PATH).text
    clock.now = first["expires"]
    assert member.get(url).status_code == 404
    assert lookup(member, key)["draft"] is None
    work.purge()
    remaining = lookup(member, key)
    assert remaining["history"] == [latest]
    with get_conn() as db:
        assert load(db, f"draft.{key}.1", None) is None
        assert len(load(db, work.private_key(remaining), {})["versions"]) == 1
    act(member, remaining, "delete_draft", version=latest["id"]).raise_for_status()
    assert not lookup(member, key)["history"]
    assert lookup(boss, key)["versions"][0]["text"] == "原稿"


def test_ai_versions_failure_and_reassignment(monkeypatch, temp_db, clock):
    admin, boss, lead, member, other, ids = setup(monkeypatch, temp_db)
    key = create(boss, ids["staff"], ids["boss"]).json()["id"]
    act(member, lookup(member, key), "accept").raise_for_status()
    act(member, lookup(member, key), "edit", text="第一版").raise_for_status()
    monkeypatch.setattr(work, "ai_config", lambda *args: ("commerce", {}))
    monkeypatch.setattr(work, "generate_text", lambda *args, **kwargs: "模型初稿")
    clock.now += 35
    act(member, lookup(member, key), "generate", consent=True).raise_for_status()
    before = lookup(member, key)
    second, first = before["history"]
    assert second["expires"] - first["expires"] == 35
    monkeypatch.setattr(work, "generate_text", lambda *args, **kwargs: "")
    act(member, before, "generate", consent=True).raise_for_status()
    after = lookup(member, key)
    assert after["draft"]["state"] == "error" and after["draft"]["text"] == "模型初稿"
    assert after["history"] == before["history"]
    act(lead, lookup(lead, key), "reassign", assignee=ids["lead"]).raise_for_status()
    assert not lookup(lead, key)["history"]
    url = f"{PATH}/{key}/drafts/{second['id']}"
    assert member.get(url).status_code == lead.get(url).status_code == 404
    clock.now = second["expires"] + work.WEEK
    work.purge()
    with get_conn() as db:
        assert not load(db, work.private_key(before), None)


def test_delete_last_private_secretary_version(monkeypatch, temp_db, clock):
    admin, *_ = setup(monkeypatch, temp_db)
    job = dict(nonce="secretary-deletion", goal="个人工作简报")
    preview = admin.post(PLAN, json=job).json()["preview"]
    key = admin.post(PLAN, json=dict(job, execute=True, expected=preview)).json()["id"]
    first = lookup(admin, key)
    clock.now += 50
    act(admin, first, "edit", text="补充内容").raise_for_status()
    row = lookup(admin, key)
    act(admin, row, "delete_draft", version=row["draft"]["id"]).raise_for_status()
    last = lookup(admin, key)
    assert last["expires"] == first["expires"]
    act(admin, last, "delete_draft", version=last["history"][0]["id"]).raise_for_status()
    assert key not in admin.get(PATH).text
    with get_conn() as db:
        assert not load(db, "work."+key, None)
        assert not load(db, work.private_key(row), None)


def test_linked_cloud_job_uses_preview_and_original_task_only(monkeypatch, temp_db):
    admin, boss, lead, member, other, ids = setup(monkeypatch, temp_db)
    key = create(boss, ids["staff"], ids["boss"]).json()["id"]
    calls = []
    monkeypatch.setattr(work, "ai_config", lambda *args: ("commerce", {}))
    monkeypatch.setattr(work, "generate_text", lambda text, **kw: calls.append(text) or "小秘已整理")
    job = dict(nonce="secretary-linked", goal="整理销售文案", task=key, material="公开信息", saveToTask=True)
    assert admin.post(PLAN, json=job).status_code == 403
    plan = member.post(PLAN, json=job).json()
    assert plan["accept"] and plan["target"] == "制作单页"
    assert lookup(member, key)["status"] == "pending" and not calls
    run = dict(job, expected=plan["preview"], execute=True, taskRevision=plan["taskRevision"])
    assert member.post(PLAN, json=run).status_code == 403
    act(member, lookup(member, key), "accept").raise_for_status()
    act(member, lookup(member, key), "edit", text="不要发送这份旧稿").raise_for_status()
    assert member.post(PLAN, json=dict(run, consent=True)).status_code == 409
    assert not calls
    preview = member.post(PLAN, json=job).json()
    run.update(consent=True, taskRevision=preview["taskRevision"])
    for _ in range(2):
        assert member.post(PLAN, json=run).json()["id"] == key
    assert len(calls) == 1 and "不要发送这份旧稿" not in calls[0]
    assert all(v in calls[0] for v in ("制作单页", "只用核准数据", "公开信息", "整理销售文案"))
    assert len(member.get(PATH).json()["items"]) == 1
    task = lookup(member, key)
    assert len(task["history"]) == 2 and task["draft"]["text"] == "小秘已整理"
    assert task["status"] == "active" and not task["versions"]
    for secret in ("小秘已整理", "公开信息", "整理销售文案"):
        assert secret not in boss.get(PATH).text


def test_product_card_accepts_on_explicit_save(monkeypatch, temp_db):
    admin, boss, lead, member, other, ids = setup(monkeypatch, temp_db)
    uid = admin.get(PATH).json()["me"]["id"]
    key = create(boss, uid, ids["boss"]).json()["id"]
    job = dict(nonce="secretary-linked-card", goal="产品资料卡", sku="001-300", demo=True,
               task=key, saveToTask=True)
    preview = admin.post(PLAN, json=job).json()
    assert preview["accept"] and not preview["cloud"]
    assert lookup(admin, key)["status"] == "pending"
    run = dict(job, execute=True, taskRevision=preview["taskRevision"], expected=preview["preview"])
    assert admin.post(PLAN, json=run).json()["id"] == key
    assert admin.post(PLAN, json=run).json()["id"] == key
    task = lookup(admin, key)
    assert task["status"] == "active" and len(task["history"]) == 1
    assert task["draft"]["text"] == preview["preview"]
    assert "青柚洗手液" not in boss.get(PATH).text


def test_private_instruction_expires_before_later_edits(monkeypatch, temp_db, clock):
    from app import secretary
    monkeypatch.setattr(secretary, "time", lambda: clock.now)
    admin, *_ = setup(monkeypatch, temp_db)
    monkeypatch.setattr(work, "ai_config", lambda *args: ("", {}))
    monkeypatch.setattr(work, "generate_text", lambda *a, **kw: "首稿")
    job = dict(nonce="secretary-expire-goal", goal="仅本周使用的要求", execute=True, consent=True)
    key = admin.post(PLAN, json=job).json()["id"]
    original = lookup(admin, key)
    clock.now += 60
    act(admin, original, "edit", text="一天内的新稿").raise_for_status()
    clock.now = original["expires"]
    fresh = lookup(admin, key)
    assert fresh["criteria"] == "" and fresh["draft"]["text"] == "一天内的新稿"
    assert len(fresh["history"]) == 1
    work.purge()
    with get_conn() as db:
        assert not load(db, "work."+key, None)["criteria"]
    clock.now += 60
    work.purge()
    assert key not in admin.get(PATH).text
