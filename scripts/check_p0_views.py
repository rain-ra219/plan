"""Headless UI regression against a disposable frontend on localhost:18993.

All API calls are fixtures. No credentials, user browser profile or live data.
"""

from pathlib import Path
import json
import time
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:18993"


def check(browser, department, key, name):
    context = browser.new_context(
        base_url=BASE, viewport={"width": 1440, "height": 960}
    )
    page = context.new_page()
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    requests = []
    access = {key: name}
    user = dict(
        role="user",
        username="test",
        id="test",
        authenticated=True,
        department=department,
    )

    def fixture(route):
        path = urlsplit(route.request.url).path
        if not route.request.url.startswith(BASE + "/"):
            return route.abort()
        if not path.startswith("/api/"):
            return route.continue_()
        requests.append(path)
        if path == "/api/finance/workspace":
            time.sleep(0.4)
            return route.fulfill(
                path=str(ROOT / "backend/app/finance.html"),
                content_type="text/html; charset=utf-8",
                headers={"Cache-Control": "private, no-store"},
            )
        data = {
            "/api/auth/me": user,
            "/api/auth/capabilities": access,
            "/api/auth/account": dict(
                **user, tools=[], days={}, sessions=0, requests=0
            ),
            "/api/auth/my-runs": [],
            "/api/products": {
                "items": json.loads(
                    (ROOT / "backend/app/demo_products.json").read_text("utf8")
                )
            },
        }
        route.fulfill(json=data.get(path, {}))

    page.route("**/*", fixture)
    page.goto("/admin?view=" + key)
    nav = page.locator("#console-nav")
    account = nav.get_by_role("button", name="账号信息")
    tool = nav.get_by_role("button", name=name)
    if key == "finance":
        frame = page.frame_locator('iframe[title="财务工作台"]')
        page.get_by_text("正在准备财务工作台…").wait_for()
        frame.locator("#aging").click()
        marker = 'iframe[title="财务工作台"]'
    else:
        page.get_by_text("001-500 · 虚拟", exact=False).first.wait_for()
        marker = 'input[type="search"]'
        page.locator(marker).fill("001")
    timings = []
    for _ in range(4):
        account.click()
        page.get_by_text("我的后台任务", exact=True).wait_for()
        assert not page.locator(marker).is_visible()
        elapsed = tool.evaluate(
            """(button, selector) => new Promise((resolve,reject)=>{
          const start=performance.now();
          button.click();
          function visible(){
            const node=document.querySelector(selector);
            if(node && node.getClientRects().length){
              requestAnimationFrame(()=>resolve(performance.now()-start));
            } else if(performance.now()-start>1500) reject(new Error("not visible"));
            else requestAnimationFrame(visible);
          }
          requestAnimationFrame(visible);
        })""",
            marker,
        )
        timings.append(round(elapsed, 1))
    if key == "finance":
        assert frame.locator("#aging").get_attribute("aria-pressed") == "true"
        assert (
            requests.count("/api/finance/workspace") == 1
            and "/api/products" not in requests
        )
    else:
        assert page.locator(marker).input_value() == "001"
        assert (
            requests.count("/api/products") == 1
            and "/api/finance/workspace" not in requests
        )
    print(key, "click to visible + frame (ms)", timings, flush=True)
    access.clear()
    with page.expect_event("framenavigated", predicate=lambda f: f == page.main_frame):
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.get_by_text("我的后台任务", exact=True).wait_for()
    assert not page.locator(marker).count() and not tool.count()
    assert not errors, errors
    context.close()
    return timings


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        times = check(browser, "finance", "finance", "财务工具") + check(
            browser, "commerce", "products", "产品中心"
        )
        browser.close()
        assert max(times) <= 100, times
