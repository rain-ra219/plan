from test_agent_center import setup
from app import showcase


def test_showcase_boundaries(monkeypatch, temp_db):
    admin, users = setup(monkeypatch, temp_db)

    def ask(text, history=None, client=admin, model=False):
        return client.post(
            "/api/chat/showcase",
            json=dict(question=text, history=history or [], model=model),
        )

    for team in ("finance", "hr"):
        assert ask("查 DEMO000001", client=users[team]).status_code == 403
    assert ask("查 DEMO000001 和 DEMO000002").status_code == 422
    assert ask("查真实快递 1234567890").status_code == 422
    start = ask("查物流并帮我回复客户", client=users["commerce"]).json()
    assert "补充" in start["answer"]
    a = ask("DEMO000003", start["history"]).json()
    assert "第三条" in a["evidence"] and len(a["steps"]) == 4
    b = ask("一句话回复", a["history"]).json()
    assert "异常" in b["answer"] and len(b["answer"]) < len(a["answer"])
    c = ask("换成 DEMO000002，帮我回复", b["history"]).json()
    assert "签收" in c["answer"] and "异常" not in str(c["evidence"])
    assert "未找到" in ask("查物流 DEMO900000 帮我回复", c["history"]).json()["answer"]
    assert not ask("取消", a["history"]).json()["history"]
    h = a["history"]
    for _ in range(5):
        result = ask("查物流", h).json()
        assert "异常" in result["answer"]
        h = result["history"]
    assert len(h) == 5 and "补充" in ask("查物流", h).json()["answer"]
    monkeypatch.setattr(showcase, "plan", lambda *args: (["track", "rules"], "标准"))
    d = ask("DEMO000001", model=True).json()
    assert "第一条" in d["answer"] and len(d["steps"]) == 3
