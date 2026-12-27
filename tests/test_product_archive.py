from io import BytesIO
from zipfile import ZipFile
from test_agent_center import setup, ROOT
from app.product_archive import FIELDS

BASE = "/api/admin/archive"
HEADER = ",".join(FIELDS)
ROW = "001,001-500,测试样品,500毫升,演练,按说明使用,远离火源,后台独有"
LIVE = "/api/products?internal=true"


def sheet(rows):
    stream = BytesIO()
    with ZipFile(stream, "w") as z:
        xml = "<worksheet><sheetData>"
        for n, row in enumerate(rows, 1):
            xml += f'<row r="{n}">'
            for col, value in zip("ABCDEFGH", row.split(",")):
                xml += f'<c r="{col}{n}" t="inlineStr"><is><t>{value}</t></is></c>'
            xml += "</row>"
        z.writestr("xl/worksheets/sheet1.xml", xml + "</sheetData></worksheet>")
    return stream.getvalue()


def test_internal_lifecycle(temp_db, monkeypatch):
    admin, users = setup(monkeypatch, temp_db)
    employee = users["commerce"]
    assert employee.get(BASE).status_code == 403
    assert employee.post(BASE + "/publish", json={"version": 0}).status_code == 403
    assert users["hr"].get(LIVE).status_code == 403
    files = [
        ("files", ("a/list.csv", (HEADER + "\n" + ROW).encode("utf-8-sig"))),
        ("files", ("b/list.xlsx", sheet([HEADER, ROW.replace("500", "300")]))),
    ]
    preview = admin.post(BASE + "/preview", files=files).json()
    assert not preview["errors"] and len(preview["items"]) == 2
    assert admin.get(BASE).json()["draft"] == []
    bad = admin.post(BASE + "/preview", files=files + files).json()
    assert bad["errors"]
    invalid = admin.post(
        BASE + "/preview", files={"files": ("x.csv", HEADER + "\n003,")}
    ).json()
    assert "第 2 行" in invalid["errors"][0]

    def act(action, version, **kw):
        res = admin.post(BASE + "/" + action, json=dict(version=version, **kw))
        assert res.is_success, res.text
        return res.json()

    act("save", 0, items=preview["items"])
    assert employee.get(LIVE).json()["items"] == []
    assert admin.post(BASE + "/publish", json={"version": 0}).status_code == 409
    act("publish", 1)
    data = employee.get(LIVE)
    assert "后台独有" not in data.text and data.json()["items"][0]["code"] == "001"
    assert "测试样品" not in employee.get("/api/products").text
    ask = {"content": "查内部产品 001-500"}
    result = employee.post("/api/chat/agent", json=ask)
    assert (
        "测试样品" in result.text
        and "后台独有" not in result.text
        and "青柚" not in result.text
    )
    assert employee.post("/api/chat/messages", json=ask).status_code == 400
    assert (
        employee.post("/api/chat/agent", json=dict(ask, planning=True)).status_code
        == 400
    )
    act("remove", 2, sku="001-500")
    assert len(employee.get(LIVE).json()["items"]) == 2
    act("publish", 3)
    assert "测试样品" not in employee.post("/api/chat/agent", json=ask).text
    act("restore", 4, target=2)
    assert len(employee.get(LIVE).json()["items"]) == 1
    act("publish", 5)
    assert len(employee.get(LIVE).json()["items"]) == 2
    cfg = admin.get(ROOT).json()["teams"]["commerce"]["active"]
    for field in ["agent", "manual"]:
        cfg[field].remove("products")
    assert admin.put(ROOT + "/commerce/publish", json=cfg).is_success
    assert employee.get(LIVE).status_code == 403
    assert "测试样品" not in employee.post("/api/chat/agent", json=ask).text
