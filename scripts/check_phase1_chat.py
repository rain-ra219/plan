"""Browser regression for the local production build. All API data is synthetic."""
from playwright.sync_api import sync_playwright


def check(base="http://127.0.0.1:3000"):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        page.set_default_timeout(8000)
        calls = []
        access = {"agent": None, "hasKnowledgeBaseAccess": True, "modelConfigured": True,
                  "knowledgeBaseNames": ["虚拟库"], "knowledgeBaseCount": 1}
        entry = dict(id="first", title="旧记录", updated_at="2026-01-01", created_at="2026-01-01")

        account = dict(id="qa", role="user", username="qa")
        rechecks = []

        def respond(route):
            path = route.request.url.split("/api/")[-1]
            if path == "auth/me":
                return route.fulfill(json=account)
            if path == "chat/access?initial=true":
                rechecks.append(True)
                return route.fulfill(json=dict(user=account, access=access))
            if path == "chat/access":
                return route.fulfill(json=access)
            if path == "chat/sessions/search":
                calls.append(route.request.post_data_json)
                if len(calls) == 1:
                    return route.fulfill(status=503, json={"detail": "offline"})
                more = not calls[-1].get("before") and not calls[-1]["q"]
                return route.fulfill(json={"items": [dict(entry, id="last", title="最近记录") if more else entry],
                                           "next": dict(before="2026-02-01", before_id="last") if more else None})
            if path == "chat/sessions/first/messages":
                return route.fulfill(json=[dict(id="m", role="user", content="恢复成功", sources=[], created_at="2026-01-01")])
            return route.abort()

        page.route("**/api/**", respond)
        page.goto(base + "/chat")
        page.get_by_text("重试", exact=True).wait_for()
        assert page.locator("textarea").is_enabled()
        page.get_by_text("重试", exact=True).click()
        page.get_by_text("加载更早的对话").click()
        page.get_by_text("旧记录", exact=True).wait_for()
        assert calls[-1]["before_id"] == "last"
        page.get_by_placeholder("搜索全部历史标题").fill("旧记录")
        page.get_by_text("最近记录", exact=True).wait_for(state="hidden")
        page.get_by_text("旧记录", exact=True).click()
        assert calls[-1]["q"] == "旧记录"
        page.get_by_text("恢复成功").wait_for()
        page.reload()
        page.get_by_text("恢复成功").wait_for()
        page.get_by_text("新建对话", exact=True).click()
        assert page.evaluate("sessionStorage.getItem('plan:last:qa')") is None
        access["hasKnowledgeBaseAccess"] = False
        assert not rechecks
        page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true}))")
        page.get_by_placeholder("管理员尚未分配知识库，请联系管理员").wait_for()
        assert page.locator("textarea").is_disabled()
        assert len(rechecks) == 1
        browser.close()
        print("Verified isolated history failure, retry, pagination, search, restore, reset and revocation.")


if __name__ == "__main__":
    check()
