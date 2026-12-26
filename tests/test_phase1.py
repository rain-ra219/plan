from app import database as db, operations
from app.auth import BOOTSTRAP_ADMIN_ID
from tools.knowledge_base.service import create_knowledge_base
from tools.rag_chat import service
from test_agent_center import setup


def test_pages_search_ownership_revocation(monkeypatch, temp_db):
    admin, users = setup(monkeypatch, temp_db)
    with db.get_conn() as conn:
        kb = create_knowledge_base(conn, "synthetic")["id"]
        uid = conn.execute("SELECT id FROM users WHERE username='commerce'").fetchone()[0]
        now = db.now_iso()
        service.ensure_schema(conn)
        for i in range(131):
            conn.execute("INSERT INTO chat_sessions (id,user_id,knowledge_base_id,title,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                         (f"case{i:03}", uid if i==130 else BOOTSTRAP_ADMIN_ID, kb,
                          "old!%_" if i==0 else "other",now,now))
        assert len(service.list_sessions(conn,BOOTSTRAP_ADMIN_ID)) == 100
        assert service.session_page(conn,uid,[])["items"] == []
        with monkeypatch.context() as m:
            m.setattr(service,"session_scope_allowed",lambda c,r,u:r["id"]<"case020")
            assert len(service.session_page(conn,BOOTSTRAP_ADMIN_ID,[kb])["items"])==20
    url="/api/chat/sessions"
    seen=[]
    params={"page":"true"}
    while True:
        result=admin.get(url,params=params).json()
        seen.extend(item["id"] for item in result["items"])
        if not result["next"]:
            break
        params.update(result["next"])
    assert seen==[f"case{i:03}" for i in reversed(range(130))]
    assert [r["id"] for r in admin.get(url,params={"q":"OLD!%_"}).json()["items"]]==["case000"]
    assert admin.post(url+"/search",json={"q":"old!%_"}).json()["items"][0]["id"]=="case000"
    assert admin.get(url+"?before=x").status_code==422
    assert users["finance"].get(url+"?page=true").json()["items"]==[]
    assert users["finance"].get(url+"/case000/messages").status_code==403
    assert users["finance"].get("/api/operations").status_code==403
    operations.record("chat",503,2)
    assert admin.get("/api/operations").json()["events"][0]["status"]=="503"
