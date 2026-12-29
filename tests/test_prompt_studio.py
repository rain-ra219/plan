import pytest
from test_agent_center import ROOT, setup
from app.prompt_library import ORIGINAL, PLAN, render, validate
from app.prompt_library.actions import result_for, Action, run
from app.database import get_conn, now_iso
from tools.knowledge_base.service import create_knowledge_base
from tools.rag_chat.service import ensure_or_create_session


def test_templates():
    assert len(validate(ORIGINAL)) == len(validate(PLAN)) == 9
    for bad in [
        {"AGENT_MAIN": ""},
        {"INVALID": "x"},
        {"AGENT_MEMORY_EXTRACTION": "缺失"},
        {"KB_ANSWER": "{fake}"},
    ]:
        with pytest.raises(ValueError):
            validate(bad)
    text = render(
        {"prompts": PLAN},
        "RECOMMENDED_QUESTIONS",
        question="001{answer}",
        chunks="abc",
        answer="xyz",
        count=3,
    )
    assert "001{answer}" in text and "xyz" in text
    assert result_for("RECOMMENDED_QUESTIONS", '["abc","abc"]', set()) == {
        "questions": ["abc"]
    }
    with pytest.raises(ValueError):
        result_for(
            "AGENT_MEMORY_EXTRACTION",
            '{"decisions":[{"action":"ADD","content":"xx","sourceMessageId":"other"}]}',
            {"mine"},
        )


def test_publish_and_route(monkeypatch, temp_db):
    admin, staff = setup(monkeypatch, temp_db)
    state = admin.get(ROOT).json()
    data = state["enterprise"]
    assert len(data["library"]) == 9
    payload = dict(data["active"], prompts=PLAN)
    base = ROOT + "/enterprise/"
    assert (
        admin.put(
            base + "draft",
            json=dict(payload, prompts={"RECOMMENDED_QUESTIONS": "oops"}),
        ).status_code
        == 422
    )
    assert admin.put(base + "draft", json=payload).is_success
    assert not staff["commerce"].get("/api/chat/access").json()["agent"]["extras"]
    assert admin.put(base + "publish", json=payload).is_success
    for team, q in [
        ("commerce", "查 001 的规格"),
        ("hr", "调岗"),
        ("finance", "应收 20 实收 5"),
    ]:
        config = state["teams"][team]["active"]
        preview = admin.post(
            ROOT + "/" + team + "/preview", json=dict(content=q, config=config)
        ).json()
        live = staff[team].post("/api/chat/agent", json=dict(content=q)).json()
        assert preview["intent"] and live["intent"] == preview["intent"]
        assert (
            PLAN["AGENT_MAIN"]
            in admin.post(ROOT + "/" + team + "/effective", json={}).json()["planning"]
        )
    assert staff["hr"].get(ROOT).status_code == 403
    assert len(staff["commerce"].get("/api/chat/access").json()["agent"]["extras"]) == 4
    assert admin.put(
        base + "publish", json=dict(data["active"], version=2, prompts={})
    ).is_success
    assert not staff["commerce"].get("/api/chat/access").json()["agent"]["extras"]


def test_manual_assist(monkeypatch, temp_db):
    from app.prompt_library import actions

    admin, staff = setup(monkeypatch, temp_db)
    uid = staff["commerce"].get("/api/auth/me").json()["id"]
    with get_conn() as conn:
        kb = create_knowledge_base(conn, "demo")["id"]
    assert admin.put(
        "/api/admin/users/" + uid, json=dict(knowledgeBaseIds=[kb])
    ).is_success
    state = admin.get(ROOT).json()
    assert admin.put(
        ROOT + "/enterprise/publish",
        json=dict(state["enterprise"]["active"], prompts=PLAN),
    ).is_success
    rule = state["teams"]["commerce"]["active"]
    assert admin.put(
        ROOT + "/commerce/publish", json=dict(rule, cloud=True, cloudBases=[kb])
    ).is_success
    monkeypatch.setattr(actions, "get_model_profile_config_by_id", lambda *_: {})
    monkeypatch.setattr(
        actions,
        "generate_text",
        lambda prompt, **kwargs: '["规格？"]' if "001" in prompt else "[]",
    )
    with get_conn() as conn:
        sid = ensure_or_create_session(conn, uid, kb, "001", "")["id"]
        for role in ("user", "assistant"):
            conn.execute(
                "INSERT INTO chat_messages (id,user_id,session_id,role,content,created_at) VALUES (?,?,?,?,?,?)",
                (role, uid, sid, role, "001", now_iso()),
            )
        conn.commit()
        payload = Action(
            key="RECOMMENDED_QUESTIONS", last="assistant", version=2, consent=True
        )
        assert run(conn, uid, sid, payload, "fake") == {"questions": ["规格？"]}
        with pytest.raises((PermissionError, ValueError)):
            run(conn, "other", sid, payload, "fake")
        assert (
            conn.execute(
                "select count(*) from chat_messages where session_id=?", (sid,)
            ).fetchone()[0]
            == 2
        )


    assert admin.put(ROOT + "/context", json={"rounds": 2}).is_success
    prompts = []
    with get_conn() as conn:
        for n in range(2, 5):
            for role in ("user", "assistant"):
                marker = f"{role}-{n}"
                conn.execute(
                    "INSERT INTO chat_messages (id,user_id,session_id,role,content,created_at) VALUES (?,?,?,?,?,?)",
                    (marker, uid, sid, role, marker, now_iso()),
                )
        conn.commit()
        for key in ("CONVERSATION_SUMMARY", "AGENT_CONTEXT_COMPACTION", "AGENT_MEMORY_EXTRACTION"):
            result = '{"decisions":[]}' if key == "AGENT_MEMORY_EXTRACTION" else "摘要"
            def capture(prompt, **kwargs):
                prompts.append(prompt)
                return result
            monkeypatch.setattr(actions, "generate_text", capture)
            run(conn, uid, sid, Action(key=key, last="assistant-4", version=2, consent=True), "fake")
            assert "001" not in prompts[-1] and "user-2" not in prompts[-1]
            assert "user-3" in prompts[-1] and "user-4" in prompts[-1]
            assert ("assistant-4" in prompts[-1]) == (key != "AGENT_MEMORY_EXTRACTION")


def test_trigger_sandbox_is_not_a_grant(monkeypatch, temp_db):
    admin, staff = setup(monkeypatch, temp_db)
    cfg = admin.get(ROOT).json()["teams"]["commerce"]["active"]
    url = ROOT + "/commerce/preview"
    request = dict(
        config=cfg, content="查一下货号", trialWord="货号", trialKey="products"
    )
    result = admin.post(url, json=request).json()
    assert not result["intent"] and result["trial"][0]["key"] == "products"
    assert (
        not staff["commerce"]
        .post("/api/chat/agent", json={"content": "查一下货号"})
        .json()["intent"]
    )
    assert admin.post(url, json=dict(request, trialKey="users")).status_code == 400
