"""Product lookup and its fixtures belong to the optional product feature."""

import base64
import json
from pathlib import Path

from fastapi import APIRouter, Response

from .database import get_conn
from .product_archive import image_key, read, visible
from .catalog import load

router = APIRouter()
PRODUCTS = json.loads(Path(__file__).with_name("demo_products.json").read_text("utf8"))


@router.get("/api/products")
def products(internal: bool = False, previews: bool = False):
    if not internal:
        return dict(virtual=True, items=PRODUCTS)
    with get_conn() as conn:
        state = read(conn)
        items = visible(state)
        if previews:
            from .agent_actions import fingerprint
            prefix = "plan.v11.product-preview."
            thumbs = {row["key"][len(prefix):]: json.loads(row["value"]) for row in conn.execute(
                "SELECT key,value FROM app_settings WHERE key LIKE 'plan.v11.product-preview.%'")}
            for item in items:
                thumb = thumbs.get(item["sku"])
                if thumb and thumb["product"] == fingerprint(item):
                    item["preview"] = "data:image/webp;base64," + thumb["webp"]
        return dict(
            virtual=False,
            items=items,
            version=state["history"][0]["version"] if state["history"] else 0,
        )

@router.get("/api/products/{sku}/reference")
def product_reference(sku: str):
    from .agent_actions import fingerprint

    with get_conn() as conn:
        product = next((p for p in visible(read(conn)) if p["sku"] == sku), None)
        ref = load(conn, image_key(sku), {})
        if not product or not ref.get("photo") or ref["product"] != fingerprint(product):
            return Response(status_code=204)
        header, data = ref["photo"].split(",", 1)
        return Response(base64.b64decode(data), media_type=header[5:].split(";")[0],
                        headers={"X-Content-Type-Options": "nosniff"})
