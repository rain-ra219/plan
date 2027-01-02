from app import work_items as work
from app.database import get_conn
from app.catalog import save
from test_work_items import PATH, setup, lookup, act, create


PLAN = "/api/auth/secretary/plan"


def test_scope_preview_and_expiration(monkeypatch, temp_db):
    admin, boss, lead, employee, other, ids = setup(monkeypatch, temp_db)
    create(boss, ids["staff"], ids["boss"], hours=4).raise_for_status()
    create(boss, ids["other"], ids["boss"], name="other-assignment").raise_for_status()
    job = dict(nonce="secretary-local", goal="团队任务简报")
    assert employee.post(PLAN, json=job).status_code == 403
    assert "进行中 1 项" in lead.post(PLAN, json=job).json()["preview"]
    preview = admin.post(PLAN, json=job).json()
    assert not preview["cloud"] and "进行中 2 项" in preview["preview"]
    assert len(admin.get(PATH).json()["items"]) == 2
    assert employee.get(PATH+"/brief").json()["alerts"][0]["soon"]
    assert admin.post(PLAN, json=dict(job, execute=True, expected="stale")).status_code == 409
    data = dict(job, execute=True, expected=preview["preview"])
    key = admin.post(PLAN, json=data).json()["id"]
    assert admin.post(PLAN, json=data).json()["id"] == key
    assert key not in boss.get(PATH).text
    assert key not in employee.get(PATH).text
    item = lookup(admin, key)
    assert item["draft"]["text"] == preview["preview"]
    assert item["steps"] and admin.get(PATH+"/brief").json()["alerts"][0]["label"] == "待确认"
    with get_conn() as conn:
        row = work.load(conn, "work."+key, None)
        row["expires"] = 0
        work.write(conn, row)
        save(conn, work.private_key(row), dict(expires=0))
    assert key not in admin.get(PATH).text
    work.purge()
    with get_conn() as conn:
        assert not work.load(conn, "work."+key, None)
        assert not work.load(conn, work.private_key(row), None)


def test_product_and_private_authoring(monkeypatch, temp_db):
    admin, boss, lead, employee, other, ids = setup(monkeypatch, temp_db)
    job = dict(nonce="secretary-product", goal="产品资料卡", demo=True, sku="001-300")
    assert "青柚洗手液" in admin.post(PLAN, json=job).json()["preview"]
    assert employee.post(PLAN, json=job).status_code == 403
    with get_conn() as conn:
        save(conn, "products.internal", {"live":[dict(sku="SKU-1",name="测试品",category="其他",
             spec="100ml",use="测试",caution="测试",note="仅管理员可见")]})
    card = admin.post(PLAN, json=dict(job, demo=False, sku="SKU-1")).json()["preview"]
    assert "测试品" in card and "仅管理员可见" not in card
    assert admin.post(PLAN, json=dict(job, demo=False)).status_code == 404
    calls = []
    monkeypatch.setattr(work,"ai_config",lambda conn, uid: ("",{}))
    monkeypatch.setattr(work,"generate_text", lambda text, **kw: calls.append(text) or "我的草稿")
    task_id = create(boss, ids["staff"], ids["boss"]).json()["id"]
    job = dict(nonce="secretary-draft", goal="我的写作指令", material="内部笔记", task=task_id)
    assert admin.post(PLAN, json=job).status_code == 403
    job["task"] = ""
    preview = admin.post(PLAN, json=job).json()
    assert preview["cloud"] and not calls
    data = dict(job, execute=True, expected=preview["preview"])
    assert admin.post(PLAN, json=data).status_code == 403
    data["consent"] = True
    key = admin.post(PLAN, json=data).json()["id"]
    assert admin.post(PLAN, json=data).json()["id"] == key
    assert len(calls)==1 and "内部笔记" in calls[0]
    assert "我的草稿" not in admin.get(PATH+"/brief").text
    assert key not in boss.get(PATH).text
    assert act(admin, lookup(admin,key), "confirm", text="交付的终稿").is_success
    post = dict(confirmed=True, revision=lookup(admin,key)["revision"], title="单页", includeText=True)
    assert admin.post(f"{PATH}/{key}/submit",data=post).status_code == 400
    assert admin.post(f"{PATH}/{key}/submit",data=dict(post,receiver="boss")).is_success
    result = boss.get(PATH).text
    assert "交付的终稿" in result
    for private in ("内部笔记","我的草稿","我的写作指令","委托 AI 小秘"):
        assert private not in result
    assert key not in lead.get(PATH).text
