import pytest

from app import agents, skill_guides
from app.agent_turn import Turn
from app.catalog import REGISTRY, policy
from app.database import get_conn
from app.routers import users as accounts
from test_agent_center import ROOT, setup
from tools.model_provider import service

GUIDES = ROOT + "/guides/"
ASK = "/api/chat/agent"


def test_every_capability_has_working_example():
    assert set(skill_guides.STARTERS) == set(REGISTRY)
    for key, cap in REGISTRY.items():
        guide = skill_guides.default(key)
        assert skill_guides.matches(cap, guide, guide["example"]), key


def test_local_guide_publication_and_revocation(temp_db, monkeypatch):
    admin, staff = setup(monkeypatch, temp_db)
    employee = staff["finance"]
    path = GUIDES + "finance"
    assert employee.get(path).status_code == 403
    current = admin.get(path).json()["active"]
    assert staff["hr"].put(path + "/publish", json=current).status_code == 403
    assert admin.get(GUIDES + "unknown").status_code == 404
    new = dict(
        current, title="往来核验", triggers=["虚拟算例"], steps=["仅本地核对差异"]
    )
    for invalid in [
        dict(new, steps=[]),
        dict(new, triggers=["重复", "重复"]),
        dict(new, agent=["users"]),
    ]:
        assert admin.put(path + "/publish", json=invalid).status_code == 422
    trial = admin.post(
        path + "/trial", json=dict(guide=new, question="虚拟算例")
    ).json()
    assert trial["matched"] and trial["steps"] == new["steps"]
    assert admin.put(path + "/draft", json=new).is_success
    assert not employee.post(ASK, json=dict(content="虚拟算例")).json()["guides"]
    published = admin.put(path + "/publish", json=new).json()
    assert published["history"] == [current] and published["draft"] is None
    assert admin.put(path + "/publish", json=new).status_code == 409
    reply = employee.post(ASK, json=dict(content="虚拟算例")).json()
    assert reply["guides"][0]["steps"] == new["steps"]
    assert (
        "仅本地核对差异"
        not in staff["commerce"].post(ASK, json=dict(content="虚拟算例")).text
    )
    assert "仅本地核对差异" not in employee.get("/api/chat/access").text
    assert admin.put(
        path + "/publish", json=dict(new, enabled=False, version=2)
    ).is_success
    assert employee.get("/api/finance/workspace").is_success
    assert not employee.get("/api/chat/access").json()["agent"]["tools"]
    assert not employee.post(ASK, json=dict(content="应收 120 实收 10")).json()[
        "guides"
    ]
    assert admin.put(path + "/publish", json=dict(current, version=3)).is_success
    assert (
        employee.post(ASK, json=dict(content="应收 120 实收 10")).json()["guides"][0][
            "version"
        ]
        == 4
    )


def test_no_guide_body_sent_to_planner_and_stale_turn(temp_db, monkeypatch):
    admin, users = setup(monkeypatch, temp_db)
    user = users["finance"]
    uid = user.get("/api/auth/me").json()["id"]
    path = GUIDES + "finance"
    guide = dict(
        admin.get(path).json()["active"], steps=["内部虚拟标记"], title="内部标题"
    )
    with get_conn() as conn:
        turn = Turn(conn, uid, "finance", policy(conn, "finance"))
        assert admin.put(path + "/publish", json=guide).is_success
        with pytest.raises(PermissionError):
            turn.check()
    monkeypatch.setattr(
        accounts, "public_chat_settings_dict", lambda c: dict(modelProfileId="fake")
    )
    monkeypatch.setattr(agents, "get_model_profile_config_by_id", lambda *a: {})

    def plan(prompt, config, system):
        assert (
            "内部虚拟标记" not in prompt + system and "内部标题" not in prompt + system
        )
        return '["finance"]'

    monkeypatch.setattr(service, "generate_text", plan)
    reply = user.post(ASK, json=dict(content="应收 90 实收 80", planning=True)).json()
    assert reply["guides"][0]["steps"] == guide["steps"]
    assert "少收" in reply["answer"]


def test_sku_selection_resumes_image_preflight_only(temp_db, monkeypatch):
    admin, staff = setup(monkeypatch, temp_db)
    client = staff["commerce"]
    first = client.post(ASK, json=dict(content="产品 001 准备主图")).json()
    assert first["context"]["pendingImage"] and "未提交" in first["answer"]
    assert not any(s["kind"] == "workflow" for s in first["steps"])
    question = dict(content="第二个", context=first["context"])
    second = client.post(ASK, json=question).json()
    assert second["context"]["sku"] == "001-500"
    assert second["steps"][-1]["kind"] == "workflow" and "未提交" in second["answer"]
    assert [g["key"] for g in second["guides"]] == ["products", "mainImage"]
    path = GUIDES + "mainImage"
    assert admin.put(
        path + "/publish", json=dict(admin.get(path).json()["active"], enabled=False)
    ).is_success
    assert "mainImage" not in client.post(ASK, json=question).text
    config = admin.get(ROOT).json()["teams"]["commerce"]["active"]
    config["agent"].remove("products")
    assert admin.put(ROOT + "/commerce/publish", json=config).is_success
    assert not client.post(ASK, json=question).json()["guides"]
