import pytest
from app import agents
from app.database import get_conn
from app.routers import users as accounts
from test_agent_center import ROOT, setup
from tools.knowledge_base.service import create_knowledge_base
from tools.model_provider import service

ENTERPRISE = ROOT + "/enterprise/"
ACCESS = "/api/chat/access"
ASK = "/api/chat/agent"


def test_shared_identity_draft_publish_rollback_and_access(monkeypatch, temp_db):
    admin, staff = setup(monkeypatch, temp_db)
    original = admin.get(ROOT).json()
    company = original["enterprise"]["active"]
    assert company["version"] == 1
    current = {k: c.get(ACCESS).json()["agent"] for k, c in staff.items()}
    assert len({a["name"] for a in current.values()}) == 3
    assert {a["enterpriseName"] for a in current.values()} == {company["name"]}
    for client in staff.values():
        assert client.put(ENTERPRISE + "publish", json=company).status_code == 403
        assert client.post(ROOT + "/finance/effective", json={}).status_code == 403
    custom = dict(company, name="联合助手", identity="共用测试身份")
    for bad in [
        dict(custom, identity=" "),
        dict(custom, manual=["users"]),
        dict(custom, answer="x" * 601),
    ]:
        assert admin.put(ENTERPRISE + "draft", json=bad).status_code == 422
    assert admin.put(ENTERPRISE + "draft", json=custom).is_success
    assert admin.get(ROOT).json()["enterprise"]["active"] == company
    before = staff["commerce"].post(ASK, json={"content": "001"}).json()
    assert before["enterpriseVersion"] == 1
    assert (
        "共用测试身份"
        in admin.post(ROOT + "/finance/effective", json={"company": custom}).json()[
            "planning"
        ]
    )
    assert admin.put(ENTERPRISE + "publish", json=custom).json()["version"] == 2
    assert admin.put(ENTERPRISE + "publish", json=custom).status_code == 409
    assert (
        staff["commerce"]
        .post(ASK, json={"content": "第二个规格", "context": before["context"]})
        .status_code
        == 409
    )
    state = admin.get(ROOT).json()
    assert state["teams"] == original["teams"]
    assert state["enterprise"]["draft"] is None
    for team, client in staff.items():
        effective = client.get(ACCESS).json()["agent"]
        assert effective == dict(
            current[team], enterpriseName="联合助手", enterpriseVersion=2
        )
        assert "共用测试身份" not in str(effective)
    old = state["enterprise"]["versions"][0]
    assert admin.put(ENTERPRISE + "publish", json=dict(old, version=2)).json() == dict(
        company, version=3
    )


def test_effective_planner_matches_preview_and_no_cross_department_tools(
    monkeypatch, temp_db
):
    admin, staff = setup(monkeypatch, temp_db)
    state = admin.get(ROOT).json()
    corp = state["enterprise"]["active"]
    rule = state["teams"]["finance"]["active"]
    override = dict(rule, overrides={"routing": "仅核算指定金额", "knowledge": "   "})
    assert admin.put(ROOT + "/finance/publish", json=override).is_success
    preview = admin.post(ROOT + "/finance/effective", json={}).json()
    assert preview["sources"] == dict(knowledge="企业", routing="部门", answer="企业")
    assert (
        "仅核算指定金额" in preview["planning"]
        and corp["routing"] not in preview["planning"]
    )
    assert corp["knowledge"] in preview["cloud"] and corp["answer"] in preview["cloud"]
    assert [s["id"] for s in preview["skills"]] == ["finance"]
    assert (
        "仅核算指定金额"
        not in admin.post(ROOT + "/hr/effective", json={}).json()["cloud"]
    )
    monkeypatch.setattr(
        accounts, "public_chat_settings_dict", lambda c: dict(modelProfileId="fake")
    )
    monkeypatch.setattr(agents, "get_model_profile_config_by_id", lambda *a: {})

    def planner(prompt, config, system):
        assert system == preview["planning"]
        assert "finance" in prompt and "products" not in prompt
        return '["finance"]'

    monkeypatch.setattr(service, "generate_text", planner)
    assert (
        "少收"
        in staff["finance"]
        .post(ASK, json=dict(content="应收 30 实收 10", planning=True))
        .json()["answer"]
    )
    assert admin.put(
        ROOT + "/finance/publish", json=dict(rule, version=2, overrides={"routing": ""})
    ).is_success
    assert (
        corp["routing"]
        in admin.post(ROOT + "/finance/effective", json={}).json()["planning"]
    )


def test_cloud_composition_and_stale_policy(monkeypatch, temp_db):
    admin, staff = setup(monkeypatch, temp_db)
    uid = staff["commerce"].get("/api/auth/me").json()["id"]
    with get_conn() as conn:
        kb = create_knowledge_base(conn, "virtual")["id"]
    assert admin.put(
        "/api/admin/users/" + uid, json=dict(knowledgeBaseIds=[kb])
    ).is_success
    state = admin.get(ROOT).json()
    rule = state["teams"]["commerce"]["active"]
    updated = dict(
        rule, cloud=True, cloudBases=[kb], overrides={"answer": "测试回答规则"}
    )
    assert admin.put(ROOT + "/commerce/publish", json=updated).is_success
    preview = admin.post(ROOT + "/commerce/effective", json={}).json()
    with get_conn() as conn:
        system, check = agents.attach_agent(conn, uid, {}, [kb])
        assert system == preview["cloud"] and "测试回答规则" in system
        assert "财务核对助手" not in system
        with pytest.raises(PermissionError):
            agents.attach_agent(conn, uid, {}, ["unapproved"])
        assert admin.put(
            ENTERPRISE + "publish", json=state["enterprise"]["active"]
        ).is_success
        with pytest.raises(PermissionError):
            check()
