"""Explicit, atomic import of the approved LUMORI acceptance cases. No startup seeding."""
import base64
import gzip
import hashlib
import json
import sys

from .agent_actions import fingerprint, validate_photo
from .catalog import load, save
from .database import get_conn, now_iso
from .product_archive import FIELDS, KEY, Product, image_key, merge, read, visible

MARK = "import.lumori.20261229"
SKUS = ("DEMO-SH01-500", "DEMO-SH02-400", "DEMO-SH03-450")
PREFIX = "chat_lumori_1229_"


def import_cases(conn, rows):
    conn.execute("BEGIN IMMEDIATE")
    if load(conn, MARK, None):
        return "already imported"
    if [r["product"]["SKU"] for r in rows] != list(SKUS):
        raise ValueError("Unexpected SKU list")
    user = conn.execute("SELECT id FROM users WHERE username=? AND enabled=1 AND role='admin'", ("admin",)).fetchone()
    base = conn.execute("SELECT id FROM knowledge_bases ORDER BY updated_at DESC,id LIMIT 1").fetchone()
    if not user or not base:
        raise ValueError("Admin account and an existing history parent required")
    uid, stamp = user[0], now_iso()
    state = read(conn)
    products = [Product(**{v: r["product"][k] for k, v in FIELDS.items()}).model_dump() for r in rows]
    for field in ("live", "draft"):
        for p in state[field]:
            if p["sku"].upper() in SKUS and p not in products:
                raise ValueError("Conflicting SKU, existing data retained")
        state[field] = merge(state[field], products)
    state["version"] += 1
    event = dict(at=stamp, version=state["version"])
    state["history"] = [dict(event, items=state["live"]), *state["history"]][:10]
    state["audit"] = [dict(event, action="publish", user=uid), *state["audit"]][:50]
    save(conn, KEY, state)
    public = {p["sku"]: p for p in visible(state)}
    ids = []
    for i, (r, product) in enumerate(zip(rows, products), 1):
        sku, name = product["sku"], product["name"]
        image, track = r["image"], r["tracking"]
        if image["sku"] != sku or image["name"] != name or track["tracking"] != f"DEMO{i:06d}" or name not in track["answer"]:
            raise ValueError("Case does not match product")
        for kind, field in [("reference", "reference_sha256"), ("main", "output_sha256")]:
            data = base64.b64decode(r[kind]["png"], validate=True)
            thumb = base64.b64decode(r[kind]["webp"], validate=True)
            if hashlib.sha256(data).hexdigest() != image[field] or not data.startswith(b"\x89PNG") or thumb[8:12] != b"WEBP":
                raise ValueError("Invalid acceptance image")
        photo = "data:image/png;base64," + r["reference"]["png"]
        validate_photo(photo)
        ref = dict(product=fingerprint(public[sku]), photo=photo)
        if load(conn, image_key(sku), ref) != ref:
            raise ValueError("Reference already bound or revoked")
        save(conn, image_key(sku), ref)
        save(conn, "product-preview." + sku, dict(product=ref["product"], webp=r["reference"]["webp"]))
        for kind in ("photo", "parcel"):
            sid = PREFIX + kind + str(i)
            ids.append(sid)
            if kind == "photo":
                title = "主图 · " + name + "洗发水"
                question = image["question"]
                answer = name + " 的主图已生成。\n\n虚拟商品演练 · 原始成图 1024 × 1024 · " + sku
                save(conn, "case-png." + sid, r["main"]["png"])
                save(conn, "case-preview." + sid, r["main"]["webp"])
            else:
                title = "物流 · " + name + " · " + ("等待派送", "已签收", "运输异常")[i-1]
                question = track["question"]
                answer = track["answer"]
                if i == 1:
                    answer = "已补充运单号 DEMO000001 并确认查询。\n\n" + answer
            conn.execute("INSERT INTO chat_sessions(id,user_id,knowledge_base_id,title,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                         (sid, uid, base[0], title, stamp, stamp))
            for role, content in [("user", question), ("assistant", answer)]:
                conn.execute("INSERT INTO chat_messages(id,session_id,user_id,role,content,created_at) VALUES(?,?,?,?,?,?)",
                             (sid+"_"+role, sid, uid, role, content, stamp))
    save(conn, MARK, dict(at=stamp, sessions=ids))
    from tools.rag_chat.service import get_messages, session_page
    page = session_page(conn, uid, [base[0]])
    if not set(ids).issubset(x["id"] for x in page["items"]):
        raise ValueError("History visibility failed")
    for sid in ids:
        messages = get_messages(conn, sid, uid)
        if len(messages) != 2 or messages[0]["role"] != "user" or messages[1]["role"] != "assistant":
            raise ValueError("Missing history")
        if "photo" in sid and not load(conn, "case-png." + sid, ""):
            raise ValueError("Missing download")
    return "3 products, 6 sessions, 12 messages verified"


if __name__ == "__main__":
    with get_conn() as connection:
        print(import_cases(connection, json.loads(gzip.decompress(sys.stdin.buffer.read()))))
