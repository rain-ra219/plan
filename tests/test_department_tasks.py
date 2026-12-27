from test_agent_center import setup, ROOT
from app.agents import finance_answer
from app.intent_rules import codes


def test_task_routing_and_choices(monkeypatch, temp_db):
    admin, employees = setup(monkeypatch, temp_db)

    def ask(text, context=None, team="commerce"):
        reply = employees[team].post(
            "/api/chat/agent", json={"content": text, "context": context}
        )
        assert reply.is_success, reply.text
        return reply.json()

    first = ask("先查００１，然后准备主图")
    assert len(first["choices"]) == 2 and first["context"]["pendingImage"]
    for follow in ("500毫升", "补充装", first["choices"][1]["text"]):
        result = ask(follow, first["context"])
        assert result["context"]["sku"] == "001-500"
        assert (
            result["steps"][-1]["kind"] == "workflow" and "未提交" in result["answer"]
        )
    for text in ("查001，先别做主图", "不要生成主图，只查001", "查001泵装，不要主图"):
        assert [i["key"] for i in ask(text)["intent"]] == ["products"]
    assert not ask("取消主图", first["context"])["steps"]
    assert not ask("查001 700毫升 准备主图")["context"]["sku"]
    assert ask("查001第二个500毫升")["context"]["sku"] == "001-500"
    assert not ask("查001第一个500毫升")["context"]["sku"]
    assert "001-500" in ask("查SKU001-500")["answer"]
    compare = ask("对比001和003")
    assert all(
        sku in compare["answer"] for sku in ["001-300", "001-500", "003-1L", "003-2L"]
    )
    assert "004-80" in ask("厨房纸怎么用")["answer"]
    assert "001-300" not in ask("订单号001")["answer"]
    summary = ask("统计我的模拟询盘有多少待回复，再查店铺")
    assert "0 个会话" in summary["answer"] and "个店铺" in summary["answer"]
    assert summary["steps"][0]["kind"] == "lookup"
    config = admin.get(ROOT).json()["teams"]["commerce"]["active"]
    query = "统计我的模拟询盘有多少待回复，再查店铺库存"
    preview = admin.post(
        ROOT + "/commerce/preview", json=dict(content=query, config=config)
    ).json()
    live = ask(query)
    assert "库存快照" in live["answer"] and "个会话" in live["answer"]
    assert "个会话" not in preview["answer"] and "个店铺" not in preview["answer"]
    assert [s["label"] for s in preview["steps"]] == [s["label"] for s in live["steps"]]
    config["agent"].remove("tradeInbox")
    assert admin.put(ROOT + "/commerce/publish", json=config).is_success
    assert not ask("统计我的模拟询盘有多少待回复")["steps"]
    steps = ask("先转岗，然后重置密码", team="hr")
    assert "未修改" in steps["answer"] and steps["answer"].index("调岗") < steps[
        "answer"
    ].index("重置密码")
    assert "管理员账号" in ask("停用管理员账号", team="hr")["answer"]
    finance = ask(
        "应该收1,280.50元，实际到账1200元，到期日2026年1月1日，截至2026/2/1",
        team="finance",
    )
    assert (
        "少收" in finance["answer"]
        and "80.50" in finance["answer"]
        and "31 天" in finance["answer"]
    )
    assert len(finance["steps"]) == 2
    assert "还缺实收" in ask("应收100", team="finance")["answer"]


def test_ambiguous_inputs():
    assert not codes("500ml，300件，120人，订单号 001，100.99，2026-03-05")
    assert codes("对比001-500和003-1L") == ["001-500", "003-1L"]
    assert "未计算" in finance_answer("应收100美元实收200元")
    assert "31 天" in finance_answer("截至2026年2月1日，到期日2026-1-1")
    assert "少收" not in finance_answer("应收1,23实收10")
