"""Disposable Docker UI check. No production settings, credentials or paid calls."""

from pathlib import Path
import json
import os
from datetime import datetime
import secrets
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.auth import hash_password


def docker(*args, **kwargs):
    subprocess.run(["docker", *args], check=True, **kwargs)


def check_tracking(page, team, backend):
    def calls():
        code = """from app.database import get_conn
with get_conn() as c:
    print(c.execute("SELECT COUNT(*) FROM mcp_call_logs WHERE tool_name='get_shipment_tracking'").fetchone()[0])"""
        return int(subprocess.check_output(["docker", "exec", backend, "python", "-c", code]))

    cases = [
        ("补单号", "客户问快递到哪里了", "DEMO000001", "广州分拨中心", "青柚晨露"),
        ("只发单号", "DEMO000002", "DEMO000002", "已签收", "桂花微风"),
        ("异常件", "帮我查下快递 demo000003 到哪了", "DEMO000003", "运输异常", "雪松夜雨"),
        ("查无此单", "查物流 DEMO999999", "DEMO999999", "未找到该运单", ""),
        ("取消", "查快递 DEMO000002", "DEMO000002", "已取消查询", ""),
        ("多单", "查物流 DEMO000001 和 DEMO000003", "", "请每次提供一个快递单号", ""),
    ] if team == "commerce" else [("跨部门", "查快递 DEMO000001", "", "", "")]
    box = page.locator(".public-composer textarea")
    shipment = page.get_by_role("region", name="查询物流进度")
    entries = []
    shots = os.environ.get("PLAN_WORK_SHOTS")
    for idx, (case, question, number, expected, product) in enumerate(cases, 1):
        page.get_by_role("button", name="新建对话").first.click()
        assert not page.locator(".public-message").count()
        before = calls()
        box.fill(question)
        with page.expect_response(lambda r: r.url.endswith("/api/chat/agent")) as turn:
            box.press("Enter")
        assert turn.value.ok
        answer = turn.value.json()["answer"]
        if number:
            field = shipment.get_by_label("快递单号")
            field.wait_for()
            confirm = shipment.get_by_role("button", name="确认查询")
            if case == "补单号":
                assert confirm.is_disabled() and not field.input_value()
                field.fill(number)
            assert field.input_value() == number and calls() == before
            cancel = case == "取消"
            with page.expect_response(lambda r: "/api/chat/actions/" in r.url) as res:
                (shipment.get_by_role("button", name="取消方案") if cancel else confirm).click()
            assert res.value.ok
            data = res.value.json()
            shipment.get_by_text(expected, exact=False).wait_for()
            if cancel:
                assert data["cancelled"]
                answer = expected
            else:
                answer = data["answer"]
                assert data["status"] == "success" and "虚拟物流演练" in answer
                assert product in answer and expected in answer
                if product:
                    assert number in answer
        else:
            page.locator(".public-message.assistant:not(.pending)").wait_for()
            assert not turn.value.json().get("action") and shipment.count() == 0
            assert expected in answer and "虚拟物流演练" not in answer and "广州分拨中心" not in answer
        delta = calls() - before
        assert delta == int(bool(number) and case != "取消")
        print(team, case, "passed", delta, flush=True)
        if shots:
            path = Path(shots)
            path.mkdir(exist_ok=True, parents=True)
            page.screenshot(path=str(path / f"{team}-{idx}.png"))
            entries.append(dict(case=case, department=team, question=question, tracking=number,
                                answer=answer, mcp_calls=delta,
                                checked_at=datetime.now().astimezone().isoformat(timespec="seconds")))
            (path / f"{team}.json").write_text(json.dumps(entries, ensure_ascii=False, indent=2)+"\n",
                                                encoding="utf-8")


def verify():
    base = "http://127.0.0.1:18997"
    name = "master-test-" + secrets.token_hex(4)
    password = secrets.token_hex(16)
    env = dict(
        os.environ,
        APP_LOGIN_PASSWORD_HASH=hash_password(password),
        APP_COOKIE_SECURE="false",
        APP_SESSION_SECRET=secrets.token_hex(32),
        APP_LOGIN_USERNAME="qaadmin",
    )
    docker("network", "create", name)
    started = []
    try:
        # Run the bundled read-only ERP fixture on the disposable network only.
        fixture = Path(__file__).resolve().parents[1] / "erp_mcp"
        docker("run", "-d", "--rm", "--name", name+"-erp", "--network", name,
               "--network-alias", "demo-erp", "--mount", f"type=bind,source={fixture},target=/fixture,readonly",
               "--entrypoint", "python", "plan-backend:latest", "/fixture/server.py")
        started.append(name+"-erp")
        for kind, extra in [
            (
                "backend",
                [
                    "--network-alias",
                    "backend",
                    "--tmpfs",
                    "/app/data",
                    "--tmpfs",
                    "/app/storage",
                    "-e",
                    "APP_LOGIN_PASSWORD_HASH",
                    "-e",
                    "APP_COOKIE_SECURE",
                    "-e",
                    "APP_SESSION_SECRET",
                    "-e",
                    "APP_LOGIN_USERNAME",
                ],
            ),
            ("frontend", ["-p", "127.0.0.1:18997:3000"]),
        ]:
            container = name + "-" + kind
            docker(
                "run",
                "-d",
                "--rm",
                "--network",
                name,
                "--name",
                container,
                *extra,
                "plan-" + kind + ":latest",
                env=env,
            )
            started.append(container)
        for i in range(60):
            try:
                with urllib.request.urlopen(base + "/api/health", timeout=3) as res:
                    if res.status == 200:
                        break
            except OSError:
                time.sleep(1)
        from check_phase1_chat import check
        check(base)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            errors = []

            def login(user):
                p = browser.new_page(
                    base_url=base, viewport={"width": 1440, "height": 960}
                )
                p.on("pageerror", lambda error: errors.append(str(error)[:160]))
                p.set_default_timeout(12000)
                assert p.request.post(
                    "/api/auth/login", data=dict(username=user, password=password)
                ).ok
                return p

            p = login("qaadmin")
            p.goto("/admin")
            nav = p.locator("#console-nav")
            nav.wait_for()
            for label in ("飞书多维表格", "知识库"):
                assert nav.locator(":scope > button").filter(has_text=label).count() == 1
            for label in ("客服", "模拟店铺接待", "一键搬家", "个人店试款", "内容获客", "电商运营", "知识库问答"):
                assert label not in nav.text_content()
            assert p.request.get("/trade-inbox").status == 404
            for label in ("飞书多维表格", "知识库", "电商业务", "市场调研报告", "数据清洗"):
                nav.get_by_role("button", name=label, exact=True).click()
                if label != "电商业务":
                    p.locator(".topbar h1").filter(has_text=label).wait_for()
                if label in ("市场调研报告", "数据清洗"):
                    p.locator(".view-stage h2").filter(has_text=label).first.wait_for()
            print("Top-level navigation and renamed tools passed", flush=True)
            catalog = p.request.get("/api/auth/capabilities").json()
            assert {"knowledge", "intake", "agents", "upload", "xhsReport"} <= set(catalog)
            assert {"commerce", "acquisition", "personalShop", "migration", "tradeInbox", "support", "chat"}.isdisjoint(catalog)
            for key, label in catalog.items():
                p.goto("/admin?view=" + key)
                p.locator(".topbar h1").filter(has_text=label).wait_for()
                p.locator(".view-stage > :visible").first.wait_for()
                p.wait_for_load_state("networkidle")
                assert not p.get_by_text("当前工具暂时无法打开", exact=False).count(), key
                assert not p.locator(".workspace-body > .notice").count(), key
            print("All registered admin destinations opened", flush=True)
            teams = {
                "commerce": "电商部助手",
                "finance": "财务核对助手",
                "hr": "人事服务助手",
            }
            for team in teams:
                res = p.request.post(
                    "/api/admin/users",
                    data=dict(username=team, department=team, password=password),
                )
                assert res.ok, (res.status, team)
            p.goto("/admin?view=knowledge")
            p.get_by_placeholder("知识库名称").fill("合成资料库")
            p.get_by_role("button", name="新建知识库").click()
            p.get_by_label("资料等级").select_option("2")
            p.locator(".knowledge-upload-row input[type=file]").set_input_files(
                {
                    "name": "review.txt",
                    "mimeType": "text/plain",
                    "buffer": b"synthetic review sample",
                }
            )
            p.get_by_role("button", name="上传待审").click()
            status = p.get_by_label("按审核状态筛选")
            status.select_option("legacy")
            p.get_by_text("无匹配资料，请调整筛选条件").wait_for()
            status.select_option("attention")
            p.get_by_label("按文件名查找").fill("review.txt")
            p.get_by_role("button", name="逐份审核").click()
            p.get_by_text("synthetic review sample", exact=True).wait_for()
            assert p.get_by_role("button", name="仅批准索引").is_disabled()
            dialog = p.get_by_role("dialog", name="资料审核")
            dialog.get_by_text("修改分块参数", exact=True).click()
            dialog.get_by_label("切块长度").fill("400")
            p.once("dialog", lambda d: d.accept())
            dialog.get_by_role("button", name="保存参数并返回待审").click()
            p.locator(".document-row").filter(has_text="400/120").first.wait_for()
            assert p.locator(".document-row").filter(has_text="待审核").count() == 1
            print("Knowledge review without external calls passed", flush=True)
            p.goto("/admin?view=products")
            p.get_by_role("button", name="导入与审核").click()
            sample = "产品编号,SKU,产品名称,规格,品类,使用方法,注意事项,管理员备注\n001,001-500,内部测试样品,500毫升,演练,按说明使用,远离火源,测试管理备注"
            p.locator('input[type=file][accept=".xlsx,.csv"]').first.set_input_files(
                {
                    "name": "demo.csv",
                    "mimeType": "text/csv",
                    "buffer": sample.encode("utf-8-sig"),
                }
            )
            p.get_by_role("button", name="预览 1 个文件").click()
            p.get_by_role("button", name="确认导入草稿").click()
            p.get_by_text("保存草稿成功", exact=False).wait_for()
            p.once("dialog", lambda dialog: dialog.accept())
            p.get_by_role("button", name="审核并发布到员工端").click()
            p.get_by_text("审核并发布到员工端成功", exact=False).wait_for()
            employee = login("commerce")
            employee.goto("/admin?view=products")
            employee.get_by_role("button", name="内部产品", exact=True).click()
            employee.get_by_text("内部测试样品", exact=True).wait_for()
            assert "测试管理备注" not in employee.locator("body").inner_text()
            employee.get_by_text("向助手询问这个规格", exact=False).first.click()
            box = employee.locator(".public-composer textarea")
            box.wait_for()
            employee.wait_for_function(
                "document.querySelector('.public-composer textarea')?.value === '查内部产品 001-500'"
            )
            box.press("Enter")
            employee.locator(".public-message.assistant").filter(
                has_text="内部测试样品"
            ).wait_for()
            assert "测试管理备注" not in employee.locator("body").inner_text()
            employee.goto("/admin?view=account")
            employee.get_by_label("任务状态").select_option("paused")
            employee.get_by_label("任务名称",exact=True).fill("虚拟查询")
            employee.get_by_role("button",name="搜索",exact=True).click()
            employee.get_by_text("暂无符合条件的任务",exact=True).wait_for()
            employee.close()
            print("Archive publish and employee lookup passed", flush=True)
            p.goto("/admin?view=agents")

            def click(text):
                p.get_by_role("button", name=text, exact=True).click()

            click("对话记忆")
            rounds = p.get_by_label("上下文轮数")
            assert rounds.input_value() == "5"
            p.get_by_text("第 7 次提问时，参考第 2 至 6 轮").wait_for()
            if os.environ.get("PLAN_TEST_SCREENSHOT"):
                p.screenshot(path=os.environ["PLAN_TEST_SCREENSHOT"])
            rounds.select_option("2")
            p.get_by_text("第 7 次提问时，参考第 5 至 6 轮").wait_for()
            click("保存设置")
            p.get_by_text("已保存，所有用户下次提问时生效。").wait_for()
            p.goto("/admin?view=agents&tab=context")
            assert rounds.input_value() == "2"
            rounds.select_option("5")
            click("保存设置")
            p.get_by_text("已保存，所有用户下次提问时生效。").wait_for()
            print("Conversation window saved, reloaded and restored", flush=True)
            click("模型运行")
            p.get_by_label("每月预算（元）").fill("10")
            p.get_by_label("每次预留（元）").fill("0.20")
            click("保存预算")
            p.get_by_text("预算保护已开启", exact=False).first.wait_for()
            print("Budget settings passed", flush=True)
            click("提示词与意图")
            p.get_by_label("意图演练问题").fill("查001的补充装，准备主图")
            click("分析意图")
            p.get_by_text("③ 模拟步骤", exact=True).wait_for()
            p.get_by_text("演练不提交任务", exact=False).first.wait_for()
            click("企业主助手")
            p.get_by_label("企业助手名称").fill("测试联合助手")
            click("保存企业草稿")
            p.get_by_text("企业草稿已保存", exact=False).wait_for()
            click("预览当前编辑")
            p.locator("summary").filter(has_text="技能规划指令").wait_for()
            assert "测试联合助手" in p.locator("details[open]").first.inner_text()
            click("查看生效配置")
            p.get_by_text("当前生效 · 企业 V1", exact=False).wait_for()
            assert "测试联合助手" not in p.locator("details[open]").first.inner_text()
            p.on("dialog", lambda d: d.accept())
            click("发布到全部门")
            p.get_by_text("企业助手已发布", exact=False).wait_for()
            click("部门助手")
            p.get_by_role("button", name="财务部 · V1", exact=False).click()
            p.locator("summary").filter(has_text="部门规则").click()
            p.get_by_label("回答格式 · 继承企业").fill("核算时注明单位")
            click("发布到财务部")
            p.get_by_text("新版本已发布", exact=False).wait_for()
            click("查看生效配置")
            p.get_by_text("当前生效 · 企业 V2 / 部门 V2").wait_for()
            assert p.request.patch("/api/modules/image-generator", data={"enabled": True}).ok
            fixture_server = p.request.post("/api/mcp/servers", data={
                "name": "虚拟 ERP", "endpoint_url": "http://demo-erp:8001/mcp"
            }).json()["id"]
            assert p.request.post("/api/mcp/servers/"+fixture_server+"/discover").ok
            assert p.request.post("/api/mcp/mappings", data=dict(
                server_id=fixture_server, tool_name="get_shipment_tracking",
                capability="erp.logistics.read", enabled=True, read_only=True,
                chat_enabled=True, allowed_roles=["user"],
            )).ok
            for team, label in teams.items():
                emp = login(team)
                emp.goto("/chat")
                emp.get_by_role("heading", name="测试联合助手").wait_for()
                emp.get_by_text(label + " · 岗位", exact=False).first.wait_for()
                text, expected = {
                    "commerce": ("查001并准备主图", "001-500"),
                    "finance": (
                        "应收128.80 到账100，到期日2026-1-1，截至2026-2-1",
                        "少收",
                    ),
                    "hr": ("先转岗，再重置密码", "重置密码"),
                }[team]
                dept = {"commerce": "电商部", "finance": "财务部", "hr": "人事部"}[team]
                trigger = emp.locator("button[aria-controls=tool-access]")
                assert dept in trigger.inner_text() and team in trigger.inner_text()
                trigger.click()
                tools = emp.get_by_role("region", name="我的工具权限")
                assert ("商品图片生成" in tools.inner_text()) == (team == "commerce")
                assert ("财务工具" in tools.inner_text()) == (team == "finance")
                trigger.press("Escape")
                assert not tools.is_visible()
                box = emp.locator(".public-composer textarea")
                emp.locator(".suggestion-grid button").first.click()
                assert box.input_value()
                assert not emp.locator(".public-message.assistant").count()
                box.fill(text)
                box.press("Enter")
                emp.locator(".public-message.assistant").filter(
                    has_text=expected
                ).first.wait_for()
                if team == "commerce":
                    emp.locator(".sku-options button").filter(
                        has_text="001-500"
                    ).click()
                    emp.locator(".public-message.assistant").nth(1).filter(
                        has_text="尚未执行"
                    ).wait_for()
                    box.fill("帮我做一张内部测试样品的主图")
                    box.press("Enter")
                    emp.get_by_text("还没有获准用于生图的原图", exact=False).first.wait_for()
                    assert not emp.request.get("/api/product-tasks").json()
                elif team == "finance":
                    assert (
                        "31 天"
                        in emp.locator(".public-message.assistant").first.inner_text()
                    )
                else:
                    assert (
                        "未修改"
                        in emp.locator(".public-message.assistant").first.inner_text()
                    )
                if team=="commerce":
                    emp.get_by_role("button", name="协同演示").click()
                    demo=emp.get_by_role("dialog",name="售后协同演示")
                    for question, expected in [
                        ("客户没收到货，查 DEMO000003，按制度帮我回复","第三条"),
                        ("语气再温和一点","理解您"),
                        ("换成 DEMO000002，帮我回复","第二条"),
                        ("只查 DEMO000001","广州分拨中心"),
                    ]:
                        field=demo.get_by_label("演练问题")
                        field.fill(question)
                        field.press("Enter")
                        demo.locator("article").last.filter(has_text=expected).wait_for()
                        if os.environ.get("PLAN_DEMO_DIR"):
                            emp.screenshot(path=os.environ["PLAN_DEMO_DIR"]+"/"+expected+".png")
                    demo.get_by_role("button",name="新对话").click()
                    assert not demo.locator("article").count()
                    demo.get_by_role("button",name="关闭").click()
                    print("Showcase passed",flush=True)
                check_tracking(emp, team, name+"-backend")
                print(team, "passed", flush=True)
            click("企业主助手")
            click("载入 V1")
            click("发布到全部门")
            p.get_by_text("企业助手已发布", exact=False).wait_for()
            state = p.request.get("/api/admin/agents").json()
            assert state["enterprise"]["active"]["version"] == 3
            assert (
                state["teams"]["finance"]["active"]["overrides"]["answer"]
                == "核算时注明单位"
            )
            assert not errors, errors
            browser.close()
            print("UI passed", flush=True)
    finally:
        for c in reversed(started):
            docker("stop", c)
        docker("network", "rm", name)


if __name__ == "__main__":
    verify()
