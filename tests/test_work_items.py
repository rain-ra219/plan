from datetime import datetime, timedelta, timezone

from app import work_items as work
from app.database import get_conn
from app.catalog import save
from test_organization import setup_team, change

PATH = "/api/auth/work"


def setup(monkeypatch, temp_db):
    admin, clients, ids = setup_team(monkeypatch, temp_db)
    assert change(admin, userId=ids["boss"], position="owner").is_success
    assert change(admin, userId=ids["lead"], unitId="commerce", position="manager").is_success
    assert change(admin, userId=ids["staff"], unitId="commerce").is_success
    return admin, *clients.values(), ids


def create(client, who, recipient, name="assignment-1234", parent="", hours=24, rev=0):
    return client.post(PATH, json=dict(title="制作单页", criteria="只用核准数据",
        nonce=name, parent=parent, revision=rev, assignee=who, receiver=recipient,
        due=(datetime.now(timezone.utc)+timedelta(hours=hours)).isoformat()))


def lookup(client, key):
    return next(t for t in client.get(PATH).json()["items"] if t["id"] == key)


def act(client, task, name, **kw):
    return client.post(f"{PATH}/{task['id']}/action", json=dict(action=name, revision=task["revision"], **kw))


def test_assignment_archive_and_revision(monkeypatch, temp_db):
    admin, boss, lead, employee, other, ids = setup(monkeypatch, temp_db)
    assert create(employee, ids["staff"], ids["staff"]).status_code == 403
    parent = create(boss, ids["lead"], ids["boss"]).json()["id"]
    assert act(lead, lookup(lead, parent), "accept").is_success
    assert create(lead, ids["staff"], "", "sub-task-1234", parent, 30, 2).status_code == 400
    key = create(lead, ids["staff"], "", "sub-task-1234", parent, 12, 2).json()["id"]
    assert not other.get(PATH).json()["items"]
    assert other.get(PATH + "/brief").json()["count"] == 0
    reminder = employee.get(PATH + "/brief").json()
    assert reminder["count"] == 1 and reminder["items"][0]["id"] == key
    assert reminder["items"][0]["label"] == "待接单"
    assert "criteria" not in reminder["items"][0]
    assert act(lead, lookup(lead, key), "accept").status_code == 403
    assert act(employee, lookup(employee, key), "accept").is_success
    assert act(employee, lookup(employee, key), "confirm", text="个人成稿").is_success
    for client in (admin, boss, lead, other):
        assert "个人成稿" not in client.get(PATH).text
    endpoint = f"{PATH}/{key}/submit"
    data = dict(confirmed="true", revision=lookup(employee,key)["revision"])
    assert employee.post(endpoint, data=data, files={"attachment":("a.pdf", b"%PDF-1")}).is_success
    assert employee.post(endpoint, data=data, files={"attachment":("a.pdf", b"%PDF-1")}).status_code == 409
    assert "个人成稿" not in boss.get(PATH).text
    assert lookup(boss, parent)["status"] == "collected"
    assert boss.get(PATH + "/brief").json()["items"][0]["label"] == "待验收"
    assert employee.get(PATH + "/brief").json()["count"] == 0
    url = f"{PATH}/{key}/file/1"
    assert boss.get(url).content == b"%PDF-1"
    assert lead.get(url).status_code == 403
    assert other.get(url).status_code == 404
    assert act(boss, lookup(boss, key), "return", text="补充规格").is_success
    assert lookup(boss, parent)["status"] == "revision"
    assert act(employee, lookup(employee, key), "confirm", text="已更新规格").is_success
    data.update(revision=lookup(employee,key)["revision"], includeText="true")
    assert employee.post(endpoint, data=data).json()["version"] == 2
    assert act(boss, lookup(boss,key), "approve").is_success
    assert lookup(lead, parent)["status"] == "approved"
    assert len(lookup(boss, key)["versions"]) == 2
    assert not lookup(lead,key)["versions"]


def test_private_model_and_expiry(monkeypatch, temp_db):
    admin, boss, lead, employee, other, ids = setup(monkeypatch, temp_db)
    key = create(boss, ids["staff"], ids["boss"]).json()["id"]
    assert act(employee, lookup(employee,key), "accept").is_success
    started = lookup(employee,key)
    assert act(employee, started, "generate", consent=True).status_code == 403
    monkeypatch.setattr(work,"ai_config",lambda conn, uid: ("commerce",{}))
    monkeypatch.setattr(work,"generate_text",lambda *a,**kw:"仅员工本人查看")
    assert act(employee, started, "generate").status_code == 403
    assert act(employee, started, "generate", consent=True).is_success
    assert act(employee, started, "generate", consent=True).status_code == 409
    item = lookup(employee,key)
    assert item["draft"]["state"] == "ready"
    brief = employee.get(PATH + "/brief")
    assert brief.json()["items"][0]["label"] == "待确认"
    assert "仅员工本人查看" not in brief.text
    assert "仅员工本人查看" not in boss.get(PATH).text
    assert employee.post(f"{PATH}/{key}/submit",data=dict(confirmed=True,revision=item["revision"],includeText=True)).status_code == 409
    with get_conn() as conn:
        save(conn,work.private_key(item),dict(expires=0,state="ready",text="到期原稿"))
    assert not lookup(employee,key)["draft"]
    work.purge()
    with get_conn() as conn:
        assert not work.load(conn,work.private_key(item),None)
    assert act(employee,lookup(employee,key),"confirm",text="不随改派转移").is_success
    assert act(lead,lookup(lead,key),"reassign",assignee=ids["lead"]).is_success
    assert not lookup(lead,key)["draft"]
    assert not employee.get(PATH).json()["items"]


def test_direct_submission_does_not_require_assignment(monkeypatch, temp_db):
    admin, boss, lead, employee, other, ids = setup(monkeypatch, temp_db)
    data = dict(nonce="direct-test-001", title="外部设计稿", receiver="other", text="格栅说明")
    url = PATH + "/direct"
    assert employee.post(url, data=data).status_code == 400
    data["confirmed"] = True
    assert employee.post(url, data=data, files={"attachment":("run.exe",b"1")}).status_code == 400
    key = employee.post(url, data=data, files={"attachment":("sample.txt",b"version one")}).json()["id"]
    assert employee.post(url, data=data).json()["id"] == key
    assert not lookup(other,key)["due"]
    assert len(lookup(other,key)["versions"]) == 1
    assert other.get(f"{PATH}/{key}/file/1").content == b"version one"
    for visitor in [admin,boss,lead]:
        assert not visitor.get(PATH).json()["items"]
        assert visitor.get(f"{PATH}/{key}/file/1").status_code == 404
    assert act(other,lookup(other,key),"approve").is_success
    assert lookup(employee,key)["status"]=="approved"
