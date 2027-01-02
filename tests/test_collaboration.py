import time
from datetime import datetime, timezone, timedelta
from io import BytesIO
from zipfile import ZipFile
import pytest
from app import secretary_runs as runs
from app.database import get_conn
from app.catalog import load
from test_secretary_runs import ROOT, preview, configure
from test_work_items import setup, lookup, act, create, PATH


@pytest.fixture
def team(monkeypatch, temp_db):
    configure(monkeypatch)
    admin, boss, lead, staff, other, ids = setup(monkeypatch, temp_db)
    key = create(boss, ids["staff"], ids["boss"]).json()["id"]
    return admin, boss, lead, staff, other, ids, key


def run_all():
    for _ in range(12):
        job = runs.claim()
        if not job:
            return
        runs.execute(*job)
    raise AssertionError("worker failed to settle")


def test_price_and_due(team):
    _, boss, lead, staff, _, _, key = team
    item = lookup(staff, key)
    order = dict(
        goal="双瓶装报价表",
        task=key,
        nonce="quote-order-1001",
        formats=["xlsx"],
        followPrice=True,
    )
    late = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    assert staff.post(ROOT + "/runs", json=dict(order, due=late)).status_code == 409
    p = preview(staff, order)
    assert p["expected"]["input"]["due"] == item["due"] and p["expected"]["paid"] == 0
    staff.post(ROOT + "/runs", json=p).raise_for_status()
    assert not runs.claim()
    assert staff.get(ROOT + "/desk").json()["runs"][0]["nextCheck"]
    for price in (30, 29):
        act(
            lead,
            lookup(lead, key),
            "price",
            price=str(price),
            text="双瓶装",
            quantity=12,
        ).raise_for_status()
        run_all()
        row = staff.get(ROOT + "/desk").json()["runs"][0]
        assert (
            row["status"] == "done"
            and f"{price * 12}.00 元" in row["text"]
            and row["used"] == 0
        )
    book = staff.get(ROOT + "/desk").json()
    assert len(book["files"]) == 2

    def submit(n):
        return staff.post(
            PATH + "/" + key + "/submit",
            data=dict(
                revision=lookup(staff, key)["revision"],
                confirmed=True,
                privateFiles=[book["files"][n]["id"]],
            ),
        )

    assert submit(1).status_code == 409
    assert submit(0).is_success
    with ZipFile(BytesIO(boss.get(PATH + "/" + key + "/file/1").content)) as z:
        assert b"348.00" in z.read("xl/worksheets/sheet1.xml")


def test_refresh_without_double_charge_and_revoke(team, monkeypatch):
    _, boss, lead, staff, _, ids, key = team
    nonce = "material-update-1"
    calls = []
    monkeypatch.setattr(runs, "product", lambda *_: ("报价", [], "30 元"))
    o = preview(staff, dict(goal="写介绍", task=key, nonce=nonce, sku="a"))
    staff.post(ROOT + "/runs", json=o).raise_for_status()
    monkeypatch.setattr(runs, "product", lambda *_: ("报价", [], "29 元"))
    assert not runs.claim()
    url = ROOT + "/runs/" + nonce + "/recheck"
    check = staff.post(url, json={}).json()["preview"]
    assert check["changes"][0]["after"] == "29 元"
    monkeypatch.setattr(runs, "product", lambda *_: ("报价", [], "28 元"))
    assert staff.post(url, json=dict(expected=check, consent=True)).status_code == 409
    check = staff.post(url, json={}).json()["preview"]
    staff.post(url, json=dict(expected=check, consent=True)).raise_for_status()
    job = runs.claim()
    act(lead, lookup(lead, key), "reassign", assignee=ids["lead"]).raise_for_status()
    monkeypatch.setattr(runs, "generate_text", lambda *args, **kw: calls.append(True))
    runs.execute(*job)
    assert not calls and not staff.get(ROOT + "/desk").json()["runs"]
    assert not lookup(lead, key)["draft"]


def test_review_signal_and_limited_repair(team, monkeypatch):
    _, boss, lead, staff, _, ids, key = team
    original = runs.generate_text
    calls = []

    def text(body, **kw):
        calls.append(body)
        return original(body, **kw) if len(calls) == 1 else "保湿"

    monkeypatch.setattr(runs, "generate_text", text)
    o = preview(
        staff,
        dict(
            goal="写约 100 字",
            material="洗发液",
            task=key,
            nonce="edit-allowed-01",
            improve=True,
        ),
    )
    staff.post(ROOT + "/runs", json=o).raise_for_status()
    run_all()
    d = staff.get(ROOT + "/desk").json()["runs"][0]
    assert len(calls) == 3 and d["status"] == "attention" and d["needsReview"]
    assert not lookup(staff, key)["draft"]
    assert not runs.check_copy(
        "提要", "不添加认证、销量第一和杀菌信息。", {"产品中心": "洗发水"}
    )


def test_receivers_and_withdrawal(team):
    admin, boss, lead, staff, other, ids, _ = team
    key = "multi-version-001"
    boss.post(
        PATH,
        json=dict(
            title="渠道单页",
            criteria="定稿",
            assignee=ids["staff"],
            receiver=ids["boss"],
            copyUnit="commerce",
            nonce=key,
            due=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        ),
    ).raise_for_status()
    act(staff, lookup(staff, key), "accept").raise_for_status()
    row = lookup(staff, key)
    url = PATH + "/" + key + "/submit"
    data = dict(confirmed=True, revision=row["revision"])
    assert (
        staff.post(url, data=data, files={"attachment": ("v.txt", b"demo")}).status_code
        == 409
    )
    data["audience"] = ",".join(sorted(row["audience"]))
    staff.post(
        url, data=data, files={"attachment": ("v.txt", b"demo")}
    ).raise_for_status()
    link = PATH + "/" + key + "/file/1"
    assert lead.get(link).content == b"demo"
    assert admin.get(link).status_code == 403 and other.get(link).status_code == 404
    assert act(lead, lookup(lead, key), "approve").status_code == 403
    act(staff, lookup(staff, key), "withdraw", text="需核对").raise_for_status()
    assert lead.get(link).status_code == 403 and boss.get(link).status_code == 403
    act(lead, lookup(lead, key), "receipt", number=1).raise_for_status()
    assert lookup(staff, key)["versions"][0]["receipts"] == 1


def test_timeline_and_metrics(team):
    admin, boss, lead, staff, other, ids, key = team
    t = lookup(staff, key)
    at = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    act(staff, t, "hold", text="缺规格", waitFor="采购", due=at).raise_for_status()
    assert (
        staff.post(
            ROOT + "/runs",
            json=dict(nonce="waiting-test-job", goal="执行任务", task=key),
        ).status_code
        == 409
    )
    act(staff, lookup(staff, key), "clear").raise_for_status()
    later = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    act(
        staff, lookup(staff, key), "extend", text="等样品", due=later
    ).raise_for_status()
    act(lead, lookup(lead, key), "reschedule").raise_for_status()
    assert lookup(staff, key)["originalDue"] == t["due"]
    act(staff, lookup(staff, key), "accept").raise_for_status()
    for i in (1, 2):
        act(staff, lookup(staff, key), "confirm", text=f"交付 {i}").raise_for_status()
        staff.post(
            PATH + "/" + key + "/submit",
            data=dict(
                confirmed=True,
                includeText=True,
                revision=lookup(staff, key)["revision"],
            ),
        ).raise_for_status()
        act(
            boss, lookup(boss, key), "return" if i == 1 else "approve", text="请补齐"
        ).raise_for_status()
    m = admin.get(PATH).json()["metrics"]
    assert m["total"] == m["accepted"] == m["graded"] == 1 and m["passed"] == 0
    assert not lookup(admin, key)["versions"]
    assert not staff.get(PATH).json()["metrics"]


def test_running_cancel_prevents_next_step(team, monkeypatch):
    admin, boss, lead, staff, other, ids, key = team
    order = preview(staff, dict(goal="准备资料", task=key, nonce="running-cancel-1"))
    staff.post(ROOT + "/runs", json=order).raise_for_status()
    r, k = runs.claim()

    def cancel(*args, **kw):
        staff.post(
            ROOT + "/runs/" + r["id"], json=dict(action="cancel")
        ).raise_for_status()
        return '{"objective":"测试","actions":["准备"]}'

    monkeypatch.setattr(runs, "generate_text", cancel)
    runs.execute(r, k)
    assert not runs.claim()
    with get_conn() as db:
        row = load(db, "secrun." + r["id"], None)
        assert (
            row["status"] == "cancelled" and row["steps"]["copy"]["status"] == "stopped"
        )
    assert not lookup(staff, key)["draft"]


def test_new_chat_expires_per_message_without_touching_legacy(temp_db):
    from app.secretary_history import expire_chats
    from app.database import BEIJING_TZ
    from tools.knowledge_base.service import create_knowledge_base
    from tools.rag_chat.service import ensure_or_create_session, get_messages

    now = datetime.now(BEIJING_TZ).replace(microsecond=0)
    old = (now - timedelta(hours=168)).isoformat()
    with get_conn() as db:
        base = create_knowledge_base(db, "模拟知识库")["id"]
        uid = "user_admin"
        sid = ensure_or_create_session(db, uid, base, "过期标题", "")["id"]
        db.execute(
            "INSERT INTO chat_sessions(id,user_id,knowledge_base_id,title,created_at,updated_at) VALUES('legacy',?,?,?,?,?)",
            (uid, base, "旧历史", old, old),
        )
        for i, (ident, at) in enumerate(
            [(sid, old), (sid, now.isoformat()), ("legacy", old)]
        ):
            db.execute(
                "INSERT INTO chat_messages(id,user_id,session_id,role,content,sources_json,created_at) VALUES(?,?,?,'user',?,'[]',?)",
                (str(i), uid, ident, str(i), at),
            )
        assert not expire_chats(db, now=now - timedelta(seconds=1))
        assert expire_chats(db, now=now) == 1
        assert [x["content"] for x in get_messages(db, sid, uid)] == ["1"]
        assert (
            db.execute("SELECT title FROM chat_sessions WHERE id=?", (sid,)).fetchone()[
                0
            ]
            == "近期对话"
        )
        expire_chats(db, now=now + timedelta(days=8))
        assert db.execute("SELECT id FROM chat_sessions").fetchall()[0][0] == "legacy"
        assert db.execute("SELECT count(*) FROM chat_messages").fetchone()[0] == 1


def test_practices_and_forgetting(team):
    admin, boss, *_ = team
    url = ROOT + "/preference"
    p = dict(
        mode="writing",
        keyword="月报",
        action="save",
        rule="结论先行。结论先行。这次用橙色。",
    )
    admin.post(url, json=p).raise_for_status()
    assert not boss.get(ROOT + "/desk").json()["practices"]
    info = admin.get(ROOT + "/desk").json()["practices"][0]
    assert info["rule"] == "结论先行"
    assert admin.post(url, json=dict(p, rule="报价 30 元")).status_code == 400
    o = dict(goal="写销售月报", nonce="memory-test-001")
    for mode, expected in [("disable", False), ("enable", True), ("delete", False)]:
        admin.post(url, json=dict(p, id=info["id"], action=mode)).raise_for_status()
        assert ("个人模板" in preview(admin, o)["expected"]["refs"]) == expected


def test_meeting_scope_and_version(team):
    from app import secretary_runs as sr

    admin, boss, lead, staff, other, ids, key = team
    with get_conn() as db:
        sr.commit(
            db,
            dict(
                id="meeting-shared",
                owner=ids["boss"],
                expires=time.time() + 1800,
                status="done",
                input=dict(task="", goal="例会", mode="meeting"),
                steps={},
                created=time.time(),
                info=dict(refs={}),
                minutes=dict(actions=[dict(verified=True, quote="请制作资料")]),
            ),
        )
    payload = dict(
        title="例会",
        summary="摘要",
        decisions=["采用新版"],
        audience=[],
        confirm=True,
        actions=[
            dict(
                index=0,
                title="商品介绍",
                assignee=ids["lead"],
                receiver=ids["other"],
                shareMinutes=False,
                due=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
            )
        ],
    )
    mid = boss.post(ROOT + "/runs/meeting-shared/publish", json=payload).json()["id"]
    assert not lead.get(ROOT + "/desk").json()["meetings"]
    assert not other.get(ROOT + "/desk").json()["meetings"]
    t = next(t for t in lead.get(PATH).json()["items"] if t.get("meeting") == mid)
    assert t["receiver"] == ids["other"]
    boss.post(
        ROOT + "/minutes/" + mid + "/amend",
        json=dict(version=1, summary="更新", decisions=["复核"], reason="补充"),
    ).raise_for_status()
    assert lookup(lead, t["id"])["criteria"] == t["criteria"]
    assert (
        boss.get(ROOT + "/desk").json()["meetings"][0]["editions"][0]["summary"]
        == "摘要"
    )


def test_pilot_minimal_data_and_cap(team):
    admin, boss, lead, staff, other, ids, key = team
    url = PATH + "/pilot"
    item = dict(
        task=key,
        phase="trial",
        category="设计",
        difficulty="普通",
        minutes=10,
        rework=5,
        overhead=3,
        nudges=0,
        ai="按约可用",
        firstSeconds=160,
        consent=True,
    )
    assert boss.post(url, json=item).status_code == 403
    assert staff.post(url, json=dict(item, consent=False)).status_code == 403
    for _ in range(2):
        staff.post(url, json=item).raise_for_status()
    out = boss.get(url).json()
    assert out["report"]["trial"]["minutes"] == 18 and not out["mine"]
    assert (
        out["report"]["trial"]["autonomous"] == 1
        and out["report"]["trial"]["fast"] == 1
    )
    assert not other.get(url).json()["report"]
    staff.delete(url + "/" + key).raise_for_status()
    assert not boss.get(url).json()["report"]["trial"]["count"]
    admin.post(url + "/policy", json={"cap": 1}).raise_for_status()
    assert boss.get(url + "/policy").status_code == 403
    o = preview(staff, dict(goal="制作新品", nonce="limited-studio-1"))
    staff.post(ROOT + "/runs", json=o).raise_for_status()
    run_all()
    assert staff.get(ROOT + "/desk").json()["runs"][0]["status"] == "blocked"
    assert admin.get(url + "/policy").json()["used"] == 1
    admin.post(url + "/policy", json={"paused": True, "version": 1}).raise_for_status()
    o = preview(staff, dict(goal="准备资料", nonce="limited-studio-2"))
    assert staff.post(ROOT + "/runs", json=o).status_code == 409


def test_intent_and_seven_day_personal_files(team):
    admin, boss, lead, staff, other, ids, key = team
    data = admin.post(
        ROOT + "/understand",
        json={"goal": "明早九点半给我准备渠道单页 PDF 和培训材料，不需要主图。"},
    ).json()
    assert (
        data["pdf"]
        and data["slides"]
        and not data["hero"]
        and data["due"].endswith("09:30")
    )
    assert staff.post(
        ROOT + "/understand", json=dict(goal="制作报价表", task=key)
    ).json()["quote"]
    assert not admin.post(
        ROOT + "/understand", json=dict(goal="制作报价表", task=key)
    ).is_success
    assert (
        staff.post(
            ROOT + "/read-document", files={"file": ("a.txt", "例会".encode())}
        ).json()["text"]
        == "例会"
    )


def test_file_risk_and_org_access(team):
    from app.work_flow import risks
    from test_organization import change

    admin, boss, lead, staff, other, ids, key = team
    f = BytesIO()
    with ZipFile(f, "w") as z:
        z.writestr("xl/workbook.xml", '<sheet state="hidden"/>')
        z.writestr(
            "xl/_rels/workbook.xml.rels", '<Relationship TargetMode="External"/>'
        )
        z.writestr("xl/comments.xml", "<comments/>")
    assert len(risks("abc.xlsx", f.getvalue())) == 3
    data = dict(
        confirmed=True, nonce="personal-work-01", receiver="other", title="演示"
    )
    assert (
        staff.post(
            PATH + "/direct", data=data, files={"attachment": ("a.xlsx", f.getvalue())}
        ).status_code
        == 409
    )
    data["riskConfirmed"] = True
    staff.post(
        PATH + "/direct", data=data, files={"attachment": ("a.xlsx", f.getvalue())}
    ).raise_for_status()
    link = PATH + "/personal-work-01/file/1"
    assert other.get(link).content == f.getvalue()
    change(admin, userId=ids["other"], unitId="commerce").raise_for_status()
    assert other.get(link).status_code == 403


def test_departure_handoff_and_reviewer(team):
    from test_organization import change

    admin, boss, lead, staff, other, ids, key = team
    act(staff, lookup(staff, key), "accept").raise_for_status()
    act(staff, lookup(staff, key), "edit", text="仅本人可见").raise_for_status()
    change(admin, userId=ids["staff"], unitId="hr").raise_for_status()
    assert not staff.get(PATH).json()["items"]
    assert lookup(boss, key)["person"] == "待交接"
    act(boss, lookup(boss, key), "reassign", assignee=ids["lead"]).raise_for_status()
    assert not lookup(lead, key)["draft"]
    act(
        boss, lookup(boss, key), "reviewer", assignee=ids["other"], text="新验收人"
    ).raise_for_status()
    assert lookup(lead, key)["receiver"] == ids["other"]
    assert "仅本人可见" not in other.get(PATH).text


def test_onboarding_templates_and_quiet(team):
    admin, boss, lead, staff, other, ids, key = team
    url = PATH + "/pilot/setup"
    p = dict(
        unit="commerce",
        role="销售支持",
        examples=["使用方法和规格", "注意事项和规格", "使用方法"],
        correction="补核价",
    )
    assert staff.post(url, json=p).status_code == 403
    plan = lead.post(url, json=p).json()
    assert "复核最新核准价" in plan["rules"] and "规格" in plan["rules"]
    assert boss.post(url, json={**plan, "unit": "commerce", "confirm": True}).is_success
    assert (
        "部门职责与标准"
        in preview(staff, dict(goal="整理产品", nonce="department-order-1"))[
            "expected"
        ]["refs"]
    )
    assert (
        "部门职责与标准"
        not in preview(other, dict(goal="整理产品", nonce="department-order-2"))[
            "expected"
        ]["refs"]
    )
    staff.post(PATH + "/pilot/quiet", json={"start": 22, "end": 8}).raise_for_status()
    assert staff.get(ROOT + "/desk").json()["quiet"] == dict(start=22, end=8)


def test_same_session_return_and_no_shared_notices(team):
    from tools.knowledge_base.service import create_knowledge_base
    from tools.rag_chat.service import ensure_or_create_session

    admin, boss, lead, staff, other, ids, key = team
    with get_conn() as db:
        base = create_knowledge_base(db, "模拟资料")["id"]
        sid = ensure_or_create_session(db, ids["staff"], base, "新建聊天", "")["id"]
    job = dict(goal="请整理资料", nonce="commission-route", sourceSession=sid)
    assert boss.post(ROOT + "/runs", json=job).status_code == 409
    staff.post(ROOT + "/runs", json=preview(staff, job)).raise_for_status()
    run_all()
    assert (
        staff.get(PATH + "/brief").json()["commissions"]["origins"][0]["session"] == sid
    )
    assert not admin.get(PATH + "/brief").json()["commissions"]["origins"]


def test_office_export_hierarchy():
    from app.office_exports import slides, pdf
    from pypdf import PdfReader
    from lxml import etree

    text = "一、规格\n泵装 450 mL\n二、用法\n取适量揉搓"
    with ZipFile(BytesIO(slides("培训", text))) as z:
        assert "ppt/slideMasters/slideMaster1.xml" in z.namelist()
        assert "ppt/slideLayouts/slideLayout1.xml" in z.namelist()
        assert "ppt/theme/theme1.xml" in z.namelist()
        for idx in (1, 2):
            assert b"slideLayout" in z.read(f"ppt/slides/_rels/slide{idx}.xml.rels")
        for name in z.namelist():
            etree.fromstring(z.read(name))
    reader = PdfReader(BytesIO(pdf("商品介绍", text)))
    assert len(reader.pages) == 1
    assert (
        reader.pages[0]["/Resources"]["/Font"]["/F1"]["/DescendantFonts"][0][
            "/CIDSystemInfo"
        ]["/Registry"]
        == "Adobe"
    )
