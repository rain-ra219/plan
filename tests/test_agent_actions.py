from concurrent.futures import ThreadPoolExecutor
import json

from app.database import get_conn
from app.manual_jobs import process_next_job
from test_agent_center import ROOT, setup
from tools.rag_chat import mcp_tools


def ask(employee, text, context=None):
    response = employee.post("/api/chat/agent", json={"content": text, "context": context})
    assert response.is_success, response.text
    return response.json()


def choose(employee, plan, decision="confirm", **values):
    return employee.post("/api/chat/actions/" + plan["id"], json=dict(decision=decision, **values))


def sample(admin):
    product = dict(code="SH01", sku="SH01-500", name="青柚晨露", spec="500 mL", category="洗发水",
                   use="日常清洁", caution="请勿入眼", note="管理备注请保密")
    assert admin.post("/api/admin/archive/save", json=dict(version=0,items=[product])).is_success
    assert admin.post("/api/admin/archive/publish", json=dict(version=1)).is_success
    with get_conn() as conn:
        conn.execute("UPDATE modules SET enabled=1 WHERE id='image-generator'")
        conn.execute("""INSERT INTO module_configs(module_id,key,value,is_secret,created_at,updated_at)
            VALUES ('image-generator','apiKey','fixture',1,'2026','2026')
            ON CONFLICT(module_id,key) DO UPDATE SET value='fixture'""")


PHOTO = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
REF = "/api/admin/archive/reference/SH01-500"
QUESTION = "我要做一张青柚晨露洗发水的主图，3:4，白底，水珠和青柚切片"


def draw(client, text=QUESTION, key="a"):
    return client.post("/api/chat/agent", json=dict(content=text, imageRequestId=key*32))


def test_image_executes_once_and_delivers(monkeypatch, temp_db):
    from tools.image_generate import service
    import base64

    admin, users = setup(monkeypatch, temp_db)
    employee = users["commerce"]
    sample(admin)
    assert "原图" in draw(employee).json()["answer"]
    assert admin.put(REF, json=dict(version=2,photo="https://invalid.example/")).status_code == 422
    assert employee.put(REF, json=dict(version=2,photo=PHOTO)).status_code == 403
    assert admin.put(REF, json=dict(version=2,photo=PHOTO)).is_success
    ref_url="/api/products/SH01-500/reference"
    assert employee.get(ref_url).content == base64.b64decode(PHOTO.split(",")[1])
    assert users["finance"].get(ref_url).status_code == 403
    assert draw(users["finance"]).status_code == 403
    assert draw(employee,"不要做青柚晨露主图").status_code == 400
    assert draw(employee,"青柚晨露主图怎么做").status_code == 400
    calls = []
    def fake_api(endpoint, body, *args):
        calls.append(body)
        return base64.b64decode(PHOTO.split(",")[1]), "image/png"

    monkeypatch.setattr(service,"post_json_for_image",fake_api)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: draw(employee), range(2)))
    assert [r.status_code for r in results] == [202,202]
    assert results[0].json() == results[1].json()
    assert draw(employee,"生成青柚晨露主图").status_code == 409
    assert process_next_job()
    assert len(calls)==1
    assert calls[0]["image"]==PHOTO and QUESTION in calls[0]["prompt"] and calls[0]["aspect_ratio"]=="3:4"
    assert "管理备注" not in calls[0]["prompt"] and "日常清洁" in calls[0]["prompt"]
    job = employee.get(results[0].json()["poll_url"]).json()
    assert job["status"] == "success",job.get("error_message")
    assert "reference_image" not in job["output"]["task"]
    url = job["output"]["task"]["main_image_url"]
    assert employee.get(url).is_success and users["hr"].get(url).status_code==403
    with get_conn() as conn:
        conn.execute("UPDATE product_tasks SET updated_at='2025-01-01'")
    assert admin.post("/api/product-tasks/main-image", json={"product_name":"other"}).status_code == 202
    mine=employee.get("/api/product-tasks?limit=1").json()
    assert mine[0]["main_image_url"] == url and "product_image" not in mine[0]


def test_image_revocation_before_worker(monkeypatch, temp_db):
    admin, users = setup(monkeypatch, temp_db)
    employee = users["commerce"]
    sample(admin)
    assert admin.put(REF,json=dict(version=2,photo=PHOTO)).is_success
    rule = admin.get(ROOT).json()["teams"]["commerce"]["active"]
    assert not admin.post(ROOT+"/commerce/preview",json=dict(content=QUESTION,config=rule)).json().get("action")
    ticket=draw(employee).json()
    rule["agent"].remove("mainImage")
    assert admin.put(ROOT+"/commerce/publish",json=rule).is_success
    assert draw(employee,key="b").status_code==403
    assert process_next_job()
    job=employee.get(ticket["poll_url"]).json()
    assert job["status"]=="failed" and "权限" in job["error_message"]
    access = employee.get("/api/chat/access").json()
    assert "mainImage" in access["manual"]
    assert all(t["key"]!="mainImage" for t in access["agent"]["tools"])


def test_logistics_permissions_arguments_and_failures(monkeypatch, temp_db):
    admin, users = setup(monkeypatch, temp_db)
    employee = users["commerce"]
    assert not ask(employee, "快递到哪里了")["action"]
    server = admin.post("/api/mcp/servers", json=dict(name="虚拟 ERP", endpoint_url="https://erp.example.com/mcp")).json()
    tool = dict(name="lookup_shipment", inputSchema=dict(type="object", properties={
        "tracking_number": {"type": "string"}}, required=["tracking_number"]))
    with get_conn() as conn:
        conn.execute("UPDATE mcp_servers SET status='healthy',tools_json=? WHERE id=?",
                     (json.dumps([tool]), server["id"]))
    mapping = dict(server_id=server["id"], tool_name=tool["name"], capability="erp.shipment.read",
                   enabled=True, read_only=True, chat_enabled=True, allowed_roles=["user"])
    assert admin.post("/api/mcp/mappings", json=mapping).is_success
    calls = []

    def query(url, name, args, **_):
        calls.append(args)
        return {"content": [{"type": "text", "text": "虚拟件正在派送"}]}

    monkeypatch.setattr(mcp_tools, "call_tool", query)
    assert not ask(users["hr"], "查快递 SF12345678")["action"]
    assert not ask(employee, "不查快递 SF12345678")["action"]
    assert not ask(employee, "查物流 SF12345678 和 SF87654321")["action"]
    assert "001-500" in ask(employee, "001-500")["answer"]
    assert ask(employee, "查快递 SF12345678")["action"]["tracking"] == "SF12345678"
    assert ask(employee, "SF12345678")["action"]["tracking"] == "SF12345678"
    plan = ask(employee, "快递到哪了")["action"]
    assert not plan["tracking"] and not calls
    assert choose(employee, plan).status_code == 422
    assert choose(employee, plan, tracking="SF12345678", name="other").status_code == 422
    assert choose(employee, plan, tracking="SF12345678").json()["answer"] == "虚拟件正在派送"
    assert choose(employee, plan, tracking="SF12345678").status_code == 409
    assert calls == [{"tracking_number": "SF12345678"}]
    plan = ask(employee, "查物流")["action"]
    with get_conn() as conn:
        conn.execute("UPDATE mcp_tool_mappings SET read_only=0 WHERE server_id=?", (server["id"],))
    assert choose(employee, plan, tracking="SF12345678").status_code == 409
    assert not ask(employee, "查物流")["action"] and len(calls) == 1


def test_local_turn_database_reads(monkeypatch, temp_db):
    from types import SimpleNamespace
    from app.agents import local_request

    _, users = setup(monkeypatch, temp_db)
    uid = users["commerce"].get("/api/auth/me").json()["id"]
    request = SimpleNamespace(state=SimpleNamespace(user_id=uid))
    with get_conn() as conn:
        selects = []
        if not getattr(conn, "postgres", False):
            conn.set_trace_callback(lambda sql: selects.append(1) if sql.lstrip().upper().startswith("SELECT") else None)
        response = local_request(conn, request, "查001第二个规格，并生成主图")
        assert len(response["steps"]) == 4 and response["action"] is None
        if not getattr(conn, "postgres", False):
            assert 0 < len(selects) <= 35, len(selects)
