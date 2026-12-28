"""Disposable Docker UI check. No production settings, credentials or paid calls."""

from pathlib import Path
import os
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
            teams = {
                "commerce": "电商运营助手",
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
