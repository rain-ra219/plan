import base64
import csv
import hashlib
import json
from pathlib import Path

import pytest
from app import database as db
from app.acceptance_import import import_cases
from app.catalog import save
from app.product_archive import KEY, read
from test_agent_center import setup
from tools.knowledge_base.service import create_knowledge_base

ROOT = Path(__file__).resolve().parents[1] / "docs/acceptance/2026-12-29"


def samples():
    photos = json.loads((ROOT / "images.json").read_text("utf-8"))
    tracking = json.loads((ROOT / "tracking.json").read_text("utf-8"))
    result = []
    with (ROOT / "products.csv").open(encoding="utf-8-sig") as f:
        for item, image, case in zip(csv.DictReader(f), photos, tracking[:3], strict=True):
            row = dict(product=item, image=image, tracking=case)
            for key in ("reference", "main"):
                data = (ROOT / image[key + "_file"]).read_bytes()
                row[key] = dict(png=base64.b64encode(data).decode(), webp=base64.b64encode(b"RIFF0000WEBP").decode())
            result.append(row)
    return result


def test_acceptance_import_visibility_and_integrity(monkeypatch, temp_db):
    admin, users = setup(monkeypatch, temp_db)
    rows = samples()
    with db.get_conn() as conn:
        create_knowledge_base(conn, "演练")
        state = read(conn)
        state["draft"].append(dict(code="other", sku="other", name="保留的草稿", category="测试"))
        save(conn, KEY, state)
    with db.get_conn() as conn:
        import_cases(conn, rows)
    with db.get_conn() as conn:
        assert import_cases(conn, rows) == "already imported"
        assert len(read(conn)["draft"]) == 4
    for path in ("/api/chat/access", "/api/auth/capabilities"):
        start = admin.get(path+"?initial=true").json()
        assert start["user"]["username"] == "admin" and start["access"] == admin.get(path).json()
    live = admin.get("/api/products?internal=true&previews=true").json()
    assert len(live["items"]) == 3 and all("preview" in item and "note" not in item for item in live["items"])
    page = admin.get("/api/chat/sessions?page=true").json()
    assert len(page["items"]) == 6
    assert "data:image/" not in json.dumps(page)
    summary = admin.get("/api/dashboard?summary=true").json()
    assert summary["recentLogs"] == []
    assert summary["todayTasks"] == admin.get("/api/dashboard").json()["todayTasks"]
    assert len(admin.post("/api/chat/sessions/search", json={"q":"物流"}).json()["items"]) == 3
    for item in page["items"]:
        url = "/api/chat/sessions/" + item["id"]
        assert len(item["sample"]) == 2
        reply = admin.get(url+"/messages").json()[-1]
        assert reply["content"] == item["sample"][-1]["content"]
        assert users["commerce"].get(url+"/messages").status_code == 403
        if "downloadUrl" in reply:
            preview = item["sample"][-1]["imageUrl"]
            assert preview == url + "/preview"
            assert users["commerce"].get(preview).status_code == 403
            response = admin.get(preview)
            assert response.headers["cache-control"] == "private, no-store"
            assert response.headers["content-type"] == "image/webp"
            assert response.content == base64.b64decode(reply["imageUrl"].split(",")[1])
            assert users["commerce"].get(reply["downloadUrl"]).status_code == 403
            image = rows[int(item["id"][-1])-1]["image"]
            assert hashlib.sha256(admin.get(reply["downloadUrl"]).content).hexdigest() == image["output_sha256"]
            assert hashlib.sha256(admin.get("/api/products/"+image["sku"]+"/reference").content).hexdigest() == image["reference_sha256"]
        else:
            assert "虚拟物流演练" in reply["content"]
    assert admin.delete("/api/chat/sessions/chat_lumori_1229_photo1").is_success
    assert admin.get("/api/chat/sessions/chat_lumori_1229_photo1/preview").status_code == 404
    assert admin.get("/api/chat/sessions/chat_lumori_1229_photo1/original").status_code == 404
    with db.get_conn() as conn:
        assert import_cases(conn, rows) == "already imported"
    assert len(admin.get("/api/chat/sessions?page=true").json()["items"]) == 5


def test_bad_photo_is_atomic(monkeypatch, temp_db):
    setup(monkeypatch, temp_db)
    rows = samples()
    rows[-1]["image"]["output_sha256"] = "wrong"
    with db.get_conn() as conn:
        create_knowledge_base(conn, "演练")
    with pytest.raises(ValueError, match="Invalid acceptance image"):
        with db.get_conn() as conn:
            import_cases(conn, rows)
    with db.get_conn() as conn:
        assert not read(conn)["live"]
        assert not conn.execute("SELECT id FROM chat_sessions").fetchall()
