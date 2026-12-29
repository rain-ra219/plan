import pytest
from fastapi import HTTPException
from app.agent_turn import Turn, MAX_STEPS
from app.database import get_conn
from app.catalog import policy
from test_agent_center import setup, ROOT
from tools.rag_chat import mcp_tools

PATH = "/api/chat/agent"


def test_one_model_plan_then_local_steps(temp_db, monkeypatch):
    from app import agents
    from app.routers import users as accounts
    from tools.model_provider import service

    _, users = setup(monkeypatch, temp_db)
    client = users["commerce"]
    monkeypatch.setattr(
        accounts, "public_chat_settings_dict", lambda c: dict(modelProfileId="fixture")
    )
    monkeypatch.setattr(
        agents, "get_model_profile_config_by_id", lambda *a: {"model": "fake"}
    )
    calls = []

    def predict(prompt, config, system):
        calls.append(prompt)
        assert config["_skill_planning"]
        assert "001-500" not in prompt
        return '["products","mainImage"]'

    monkeypatch.setattr(service, "generate_text", predict)
    result = client.post(
        PATH, json=dict(content="001 第二个，帮我准备配图", planning=True)
    ).json()
    assert len(calls) == 1
    assert "001-500" in result["answer"] and result["tool"]["key"] == "mainImage"
    assert result["steps"][-1]["kind"] == "workflow"
    for invalid in ['["users"]', '["mainImage","mainImage"]', '[{"id":"mainImage"}]']:
        monkeypatch.setattr(service, "generate_text", lambda *a, **kw: invalid)
        assert not client.post(
            PATH, json=dict(content="帮我看看", planning=True)
        ).json()["steps"]


def test_sku_followup_and_revoke(temp_db, monkeypatch):
    admin, users = setup(monkeypatch, temp_db)
    client = users["commerce"]
    first = client.post(PATH, json={"content": "查 001"}).json()
    assert "001-500" in first["answer"] and "001-300" in first["answer"]
    assert [s["kind"] for s in first["steps"]] == ["lookup", "skill"]
    payload = {"content": "第二个能发 18 件吗", "context": first["context"]}
    reply = client.post(PATH, json=payload).json()
    assert "001-500" in reply["answer"] and "001-300" not in reply["answer"]
    assert "无法确认" in reply["answer"]
    other = dict(payload, context=dict(first["context"], owner="different"))
    assert client.post(PATH, json=other).status_code == 409
    assert "001-500" not in users["finance"].post(PATH, json=payload).text
    rule = admin.get(ROOT).json()["teams"]["commerce"]["active"]
    rule["agent"].remove("products")
    assert admin.put(ROOT + "/commerce/publish", json=rule).is_success
    assert "001-500" not in client.post(PATH, json=payload).text


def test_compound_tasks_and_limit(temp_db, monkeypatch):
    _, users = setup(monkeypatch, temp_db)
    client = users["commerce"]
    finance = (
        users["finance"]
        .post(
            PATH,
            json=dict(content="应收 128.80 实收 100，账龄 2026-01-01 到 2026-02-01"),
        )
        .json()
    )
    assert len(finance["steps"]) == 2
    assert "28.80" in finance["answer"] and "31 天" in finance["answer"]
    result = client.post(PATH, json=dict(content="查001第二个规格，并生成主图")).json()
    assert "001-500" in result["answer"] and "001-300" not in result["answer"]
    assert "未提交" in result["answer"]
    assert [s["kind"] for s in result["steps"]] == [
        "lookup",
        "skill",
        "skill",
        "workflow",
    ]
    result = client.post(
        PATH, json=dict(content="查产品001，客户列表、主图、市场调研、清洗")
    ).json()
    assert len(result["steps"]) <= MAX_STEPS and "步骤上限" in result["answer"]
    missing = client.post(PATH, json=dict(content="查产品999并生成主图")).json()
    assert len(missing["steps"]) == 1 and not missing["tool"]


def test_duplicate_deadline_and_revocation(temp_db, monkeypatch):
    _, users = setup(monkeypatch, temp_db)
    uid = users["finance"].get("/api/auth/me").json()["id"]
    with get_conn() as conn:
        turn = Turn(conn, uid, "finance", policy(conn, "finance"))
        calls = []

        def attempt():
            return turn.execute("skill", "finance", "finance", lambda: calls.append(1))

        attempt()
        with pytest.raises(HTTPException) as exc:
            attempt()
        assert exc.value.status_code == 409
        turn.deadline = 0
        with pytest.raises(HTTPException) as exc:
            turn.execute("balance", "finance", "finance", lambda: calls.append(2))
        assert exc.value.status_code == 504 and calls == [1]


def test_explicit_mcp_only(temp_db, monkeypatch):
    _, users = setup(monkeypatch, temp_db)
    client = users["commerce"]
    tool = dict(
        server_id="fixture",
        name="stock",
        server_name="test",
        inputSchema={"type": "object"},
        endpoint_url="https://test.invalid",
        auth_token="private",
    )
    payload = dict(
        content="只读查询",
        mcp=dict(name="stock", server="fixture", arguments={}, confirmed=True),
    )
    assert client.post(PATH, json=payload).status_code == 409
    assert users["hr"].post(PATH, json=payload).status_code == 409
    assert client.post(PATH, json=dict(payload, planning=True)).status_code == 400
    assert (
        client.post(
            PATH, json=dict(payload, mcp=dict(payload["mcp"], confirmed=False))
        ).status_code
        == 422
    )
    monkeypatch.setattr(mcp_tools, "list_chat_tools", lambda *a: [tool])
    calls = []

    def query(conn, tools, decision, timeout):
        calls.append(decision)
        assert timeout <= 6 and decision["arguments"] == {}
        return [dict(text="虚拟库存 10")]

    monkeypatch.setattr(mcp_tools, "collect_mcp_sources", query)
    answer = client.post(PATH, json=payload).json()
    assert answer["answer"] == "虚拟库存 10" and len(calls) == 1
    assert "private" not in str(answer)
    mappings = iter([[tool], []])
    monkeypatch.setattr(mcp_tools, "list_chat_tools", lambda *a: next(mappings))
    revoked = client.post(PATH, json=payload)
    assert revoked.status_code == 409 and "虚拟库存" not in revoked.text


def test_context_admin_settings_and_local_product_expiry(temp_db, monkeypatch):
    admin, users = setup(monkeypatch, temp_db)
    employee = users["commerce"]
    url = ROOT + "/context"
    assert admin.get(ROOT).json()["contextRounds"] == 5
    assert employee.put(url, json={"rounds": 1}).status_code == 403
    for invalid in (False, "2", 1.5, 0, 6, None):
        assert admin.put(url, json={"rounds": invalid}).status_code == 422

    def ask(content, context=None):
        response = employee.post(PATH, json=dict(content=content, context=context))
        assert response.is_success, response.text
        return response.json()

    product = ask("查 001")["context"]
    current = product
    for age in range(1, 5):
        current = ask("你好", current)["context"]
        assert current["age"] == age
    assert "001-500" in ask("第二个", current)["answer"]
    assert not ask("你好", current)["context"]
    assert admin.put(url, json={"rounds": 2}).is_success
    state = admin.get(ROOT).json()
    assert state["contextRounds"] == 2 and "2 轮" in state["audit"][0]["detail"]
    assert "001-500" not in ask("第二个", current)["answer"]
    assert "001-500" not in ask("第二个")["answer"]
