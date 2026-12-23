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
                "plan-enterprise-" + kind + ":1223",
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
            p.goto("/admin?view=agents")

            def click(text):
                p.get_by_role("button", name=text, exact=True).click()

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
                    "commerce": ("查001第二个", "001-500"),
                    "finance": ("应收128.80 实收100", "少收"),
                    "hr": ("离职员工", "停用"),
                }[team]
                box = emp.locator(".public-composer textarea")
                box.fill(text)
                box.press("Enter")
                emp.locator(".public-message.assistant").filter(
                    has_text=expected
                ).first.wait_for()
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
