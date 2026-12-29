from pathlib import Path
import subprocess
import sys

from fastapi import FastAPI

from app import catalog, features, tool_registry, workflow_registry
from app.main import app
from test_agent_center import ROOT, setup


def test_retired_features_cannot_be_reactivated_by_old_grants(monkeypatch, temp_db):
    admin, staff = setup(monkeypatch, temp_db)
    retired = {"commerce", "acquisition", "migration", "personalShop", "support", "tradeInbox", "chat"}
    with temp_db.get_conn() as conn:
        conn.execute("""INSERT INTO modules
            (id,name,version,enabled,status,capabilities_json,manifest_json,created_at,updated_at)
            VALUES ('commerce','电商运营','1',1,'error','[]','{}','2026-01-01','2026-01-01')""")
        conn.execute("""INSERT INTO workflows
            (id,name,description,definition_json,enabled,created_at,updated_at)
            VALUES ('commerce-price-capture','旧流程','','{}',1,'2026-01-01','2026-01-01')""")
        old = dict(catalog.defaults("commerce"), manual=["products", *retired], agent=["products", *retired])
        for key, value in (("published", old), ("draft", old), ("history", [old])):
            catalog.save(conn, key + ".commerce", value)
    assert "commerce" not in {m["id"] for m in admin.get("/api/modules").json()}
    assert "commerce" not in {m["id"] for m in admin.get("/api/dashboard").json()["abnormalModules"]}
    assert admin.patch("/api/modules/commerce", json={"enabled": True}).status_code == 404
    assert "commerce-price-capture" not in {w["id"] for w in admin.get("/api/workflows").json()}
    state = admin.get(ROOT).json()
    team = state["teams"]["commerce"]
    for rule in (team["active"], team["draft"], team["versions"][0]):
        assert rule["agent"] == rule["manual"] == ["products"]
    assert retired.isdisjoint(t["key"] for t in state["items"])
    assert retired.isdisjoint(admin.get("/api/auth/capabilities").json())
    assert staff["commerce"].get("/api/auth/capabilities").json() == {"products": "产品中心"}
    assert admin.put(ROOT + "/commerce/publish", json=old).status_code == 400
    for stem in ("acquisition", "personal-shop", "commerce", "migration", "support", "chat/trade-inbox"):
        assert not any(path.startswith("/api/" + stem) for path in app.openapi()["paths"])
    assert not any("inquiry" in path for path in app.openapi()["paths"])
    assert "/api/chat/messages" in app.openapi()["paths"]


def test_broken_optional_router_isolated(monkeypatch):
    for attr in ("ITEMS", "REGISTRY", "WORKFLOWS", "JOB_KEYS", "ADMIN"):
        monkeypatch.setattr(catalog, attr, getattr(catalog, attr).copy())
    monkeypatch.setattr(tool_registry, "UNAVAILABLE", set())
    original = features.import_module

    def load(module, package):
        if module == ".routers.xhs":
            raise ImportError("simulated missing component")
        return original(module, package)

    monkeypatch.setattr(features, "import_module", load)
    trial = FastAPI()
    features.mount_features(trial)
    paths = trial.openapi()["paths"]
    assert "/api/xhs/prompts" not in paths
    assert "/api/products" in paths and "/api/workflows/lead-import/run" in paths
    assert "xhsReport" not in catalog.defaults("commerce")["agent"]
    assert "xhs-weekly-report" not in catalog.JOB_KEYS
    assert not any(d.workflow_id.startswith("xhs-") for d in workflow_registry.list_workflow_definitions())
    assert workflow_registry.get_workflow_definition("lead-import-to-feishu")


def test_missing_product_data_does_not_block_fresh_startup():
    # Start a fresh interpreter so a previously cached module cannot hide an eager import.
    code = """
from pathlib import Path
read = Path.read_text
def without_catalog(self, *args, **kwargs):
    if self.name == 'demo_products.json':
        raise FileNotFoundError(self.name)
    return read(self, *args, **kwargs)
Path.read_text = without_catalog
from app.main import app
from app.catalog import defaults
paths = app.openapi()['paths']
assert '/api/products' not in paths and '/api/admin/archive' not in paths
assert 'products' not in defaults('commerce')['agent']
assert '/api/chat/messages' in paths and '/api/admin/agents/context' in paths
assert '/api/workflows/lead-import/run' in paths and '/api/xhs/prompts' in paths
"""
    subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1] / "backend", check=True)


def test_bad_manifest_cannot_break_healthy_workflows(tmp_path, monkeypatch):
    import json

    for i, value in enumerate([[], {"id": ["oops"], "enabled": True, "workflowIds": 1},
                               {"id": "ok", "type": "workflow", "version": "1", "name": "ok",
                                "provides": [], "enabled": True, "workflows": {"ok": "demo:run"}}]):
        folder = tmp_path / str(i)
        folder.mkdir()
        (folder / "manifest.json").write_text(json.dumps(value))
    monkeypatch.setattr(tool_registry, "TOOLS_ROOT", tmp_path)
    assert len(tool_registry.list_tool_manifests()) == 3
    assert [d.workflow_id for d in workflow_registry.list_workflow_definitions()] == ["ok"]
