"""Short-lived employee approvals. Store identifiers only, never photos or waybills."""

import base64
from datetime import datetime, timedelta
import hashlib
import json
import re
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .catalog import load, policy, save, team_for
from .database import BEIJING_TZ, module_config
from .intent_rules import normalize, requested

PREFIX = "plan.v11.approval."
TTL = timedelta(minutes=10)
WAYBILL = re.compile(r"(?<![a-z0-9-])(?=[a-z0-9-]*[0-9])[a-z0-9][a-z0-9-]{5,38}[a-z0-9](?![a-z0-9-])", re.I)
LOGISTICS = re.compile(r"快递|物流|运单|包裹|配送进度|到哪[里了]|查单号")
FIELD = re.compile(r"(?:tracking|waybill|shipment|express|logistics|mail|运单|快递)(?:number|num|no|code|id|单号|号)?", re.I)


class Decision(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    decision: Literal["confirm", "cancel"]
    tracking: str = Field(default="", max_length=40)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def issue(turn, kind, **bindings):
    now = datetime.now(BEIJING_TZ)
    # Use the existing transactional settings store on SQLite and PostgreSQL.
    turn.conn.execute(
        "DELETE FROM app_settings WHERE key >= ? AND key < ? AND updated_at <= ?",
        (PREFIX, PREFIX[:-1] + "/", (now - TTL).isoformat(timespec="seconds")),
    )
    token = uuid4().hex
    save(turn.conn, "approval." + token, dict(
        uid=turn.uid, team=turn.team, revision=turn.rules["version"],
        enterprise=turn.company["version"], kind=kind,
        expires=(now + TTL).timestamp(), **bindings,
    ))
    return dict(id=token, kind=kind, validMinutes=10)


def image_provider(conn):
    from .capability_registry import CapabilityRegistryError, get_capability_definition

    try:
        provider = get_capability_definition(conn, "image.generate")
    except CapabilityRegistryError:
        return "disabled", ""
    config = module_config(conn, provider.module_id)
    live = config.get("apiKey") or config.get("api_key")
    return ("live" if live else "placeholder"), fingerprint([provider.module_id, config])


def tracking_tools(turn):
    from tools.rag_chat.mcp_tools import list_chat_tools

    for tool in list_chat_tools(turn.conn, turn.uid):
        schema = tool["inputSchema"]
        if not isinstance(schema, dict) or not isinstance(schema.get("properties"), dict):
            continue
        fields = [k for k, spec in schema["properties"].items()
                  if FIELD.fullmatch(re.sub(r"[_-]", "", k)) and isinstance(spec, dict)
                  and spec.get("type") == "string"]
        required = schema.get("required", [])
        if (len(fields) == 1 and isinstance(required, list) and all(k in fields for k in required)
                and re.search("tracking|waybill|shipment|express|logistic|运单|快递|物流|包裹",
                              " ".join([tool["name"], tool["capability"], fields[0]]), re.I)):
            yield tool, fields[0]


def logistics_request(turn, text):
    if turn.team != "commerce" or turn.preview:
        return None
    query, excluded = requested(normalize(text))
    bare_number = re.fullmatch(r"(?=[a-z0-9]{8,40}$)(?=.*\d{5})[a-z0-9]+", query)
    if LOGISTICS.search(excluded) or not (LOGISTICS.search(query) or bare_number):
        return None
    numbers = WAYBILL.findall(query)
    if len(numbers) > 1:
        return "请每次提供一个快递单号，避免查错包裹。"
    candidates = list(tracking_tools(turn))
    if not candidates:
        if not LOGISTICS.search(query):
            return None
        return "当前没有可通过单号查询的授权物流工具。请管理员核对 ERP 连接、只读权限和参数配置。"
    if len(candidates) > 1:
        return "有多个可用物流工具，请在下方只读查询中指定系统，避免发错单号。"
    tool, field = candidates[0]
    turn.intent = [dict(key="logistics", name="物流查询", reasons=["运单查询", "已授权的只读工具"])]
    turn.action = dict(
        **issue(turn, "tracking", tool=fingerprint(tool)),
        title="查询物流进度", subject=f"{tool['server_name']} / {tool['name']}",
        field=field, tracking=numbers[0].upper() if numbers else "",
    )
    return "已匹配到只读物流工具。请核对快递单号，确认后再查询。" if numbers else "请补充快递单号，再确认查询。"


def validate_photo(photo):
    if not photo:
        return
    header, _, data = photo.partition(",")
    signatures = {"data:image/jpeg;base64": b"\xff\xd8\xff", "data:image/png;base64": b"\x89PNG\r\n\x1a\n"}
    try:
        if header not in signatures or not base64.b64decode(data, validate=True).startswith(signatures[header]):
            raise ValueError
    except ValueError:
        raise HTTPException(422, "请提供有效的 PNG 或 JPEG 商品图") from None


def decide(conn, uid, token, payload):
    from .agent_turn import Turn

    conn.execute("BEGIN IMMEDIATE")
    binding = load(conn, "approval." + token, None)
    if not binding or binding["uid"] != uid or binding["expires"] <= datetime.now(BEIJING_TZ).timestamp():
        raise HTTPException(409, "方案已处理、过期或不可用，请重新提问")
    # Claim only once, even for concurrent requests.
    if conn.execute("DELETE FROM app_settings WHERE key=?", (PREFIX + token,)).rowcount != 1:
        raise HTTPException(409, "该方案已处理")
    if payload.decision == "cancel":
        return dict(cancelled=True)
    team = team_for(conn, uid)
    if team != binding["team"] or team != "commerce":
        raise PermissionError("部门已变更，请重新提问")
    turn = Turn(conn, uid, team, policy(conn, team))
    if turn.rules["version"] != binding["revision"] or turn.company["version"] != binding["enterprise"]:
        raise PermissionError("助手配置已变更，请重新提问")
    if binding["kind"] == "tracking":
        from .routers.agents import ReadQuery

        if payload.decision != "confirm":
            raise HTTPException(422, "请只填写物流单号")
        choices = list(tracking_tools(turn))
        if len(choices) != 1 or fingerprint(choices[0][0]) != binding["tool"]:
            raise PermissionError("物流工具或权限已变化，请重新提问")
        tool, field = choices[0]
        if not WAYBILL.fullmatch(payload.tracking):
            raise HTTPException(422, "快递单号应为 7 至 40 位字母、数字或短横线")
        query = ReadQuery(server=tool["server_id"], name=tool["name"],
                          arguments={field: payload.tracking}, confirmed=True)
        # Do not hold the writer lock during a remote call. Consume even on a timeout.
        conn.commit()
        turn.expected_tool = tool
        return turn.run("", mcp=query)

    raise HTTPException(409, "请重新发起任务")


def generate_product_image(conn, request, text, request_id):
    """Resolve a published product and an approved reference before queuing a single API call."""
    from .agents import tools_for
    from .catalog import REGISTRY, available

    uid = request.state.user_id
    conn.execute("BEGIN IMMEDIATE")
    team = team_for(conn, uid)
    if request.state.user_role == "admin" and not team:
        granted = {k for k in ("products", "mainImage") if k in REGISTRY and available(conn, REGISTRY[k])}
    elif team == "commerce":
        granted = {t.key for t in tools_for(conn, team, policy(conn, team))}
    else:
        granted = set()
    if not {"products", "mainImage"} <= granted:
        raise HTTPException(403, "当前账号没有同时获得产品查询和生图权限。")
    query = normalize(text)
    if (not re.search(r"做|生成|制作|绘制|画|出图|生图|设计|拍一张|来一张|我要一张", query)
            or not re.search(r"主图|商品图|产品图|生图|生成.{0,35}图片", query)
            or re.search(r"不要(?!加|写|出现|文字|水印|有|放)|别做|先别|取消|暂不|不需要|不用|不生成|不做|怎么|如何|能否|能不能|可以吗|教程|提示词|[?？]", query)):
        raise HTTPException(400, "未执行生图。请明确说明要生成哪款商品的主图。")
    from .product_archive import read, visible, image_key

    key = "image-request." + fingerprint([uid, request_id])
    prior = load(conn, key, None)
    if prior:
        if prior["question"] != fingerprint(text):
            raise HTTPException(409, "该请求编号已使用")
        return prior["job"]

    rows = visible(read(conn))
    def mentions(identifier):
        return re.search(r"(?<![a-z0-9._-])" + re.escape(normalize(identifier)) + r"(?![a-z0-9._-])", query)

    # A click on a disambiguation choice must resolve even if the first message mentioned two SKUs.
    chosen = re.search(r"\(指定 sku ([a-z0-9._-]+)\)$", query)
    exact = [p for p in rows if (normalize(p["sku"]) == chosen[1] if chosen else mentions(p["sku"]))]
    matches = exact or [p for p in rows if normalize(p["name"]) in query or mentions(p["code"])]
    if not matches:
        matches = [p for p in rows if normalize(p["category"]) in query]
        if len(matches) == 1:
            return dict(answer="请核对要生成主图的商品。", steps=[], choices=[
                dict(label=matches[0]["name"], text=f"{text}（指定 SKU {matches[0]['sku']}）")])
    if not exact and matches:
        specific = [p for p in matches if normalize(p["spec"]).replace(" ", "") in query.replace(" ", "")]
        matches = specific or matches
    if not matches:
        return dict(answer="没有找到已发布的商品，请提供完整商品名或 SKU。", steps=[])
    if len(matches) > 1:
        return dict(answer="找到了多个规格，选一个就开始生图。", steps=[],
                    choices=[dict(label=f"{p['name']} · {p['spec']} · {p['sku']}",
                                  text=f"{text}（指定 SKU {p['sku']}）") for p in matches[:10]])
    product = matches[0]
    ref = load(conn, image_key(product["sku"]), {})
    if ref.get("product") != fingerprint(product) or not ref.get("photo"):
        return dict(answer=f"{product['name']}（{product['sku']}）还没有获准用于生图的原图，请管理员在产品中心绑定。", steps=[])
    mode, provider = image_provider(conn)
    if mode != "live":
        raise HTTPException(409, "生图服务未启用或未配置 API，未提交任务。")
    from .routers.product import ProductMainImageRequest, submit_image

    ratio = re.search(r"(?<!\d)(1:1|3:4|4:3|16:9|9:16)(?!\d)", query)
    prompt = (
        f"为{product['name']}（{product['category']}，{product['spec']}）制作一张商品主图。\n"
        f"员工要求：{text}\n产品用途：{product['use']}\n注意事项：{product['caution']}\n"
        "以随附的商品原图为准，保持包装、品牌、文字和产品外观一致。不得虚构功效、价格或认证。"
    )
    job = submit_image(conn, ProductMainImageRequest(
        product_name=f"{product['name']} · {product['sku']}", product_category=product["category"],
        main_image_ratio=ratio[1] if ratio else "1:1", prompt=prompt, reference_image=ref["photo"],
    ), from_chat=True)
    save(conn, "image-check." + job["job_id"], dict(
        uid=uid, team=team, sku=product["sku"], ref=fingerprint(ref), provider=provider,
    ))
    save(conn, key, dict(question=fingerprint(text), job=job))
    return job


def check_image_job(conn, job_id):
    from .agents import tools_for
    from .product_archive import read, visible, image_key

    check = load(conn, "image-check." + job_id, None)
    if not check:
        return
    uid, team, sku = check["uid"], check["team"], check["sku"]
    row = conn.execute("SELECT role,department,enabled FROM users WHERE id=?", (uid,)).fetchone()
    if not row or not row["enabled"] or (not team and row["role"] != "admin"):
        raise PermissionError("生图权限已变化")
    if team:
        if team_for(conn, uid) != team or not {"products", "mainImage"} <= {
            t.key for t in tools_for(conn, team, policy(conn, team))
        }:
            raise PermissionError("部门生图权限已变化")
    ref = load(conn, image_key(sku), {})
    product = next((p for p in visible(read(conn)) if p["sku"] == sku), None)
    if (fingerprint(ref) != check["ref"] or fingerprint(product) != ref.get("product")
            or image_provider(conn) != ("live", check["provider"])):
        raise PermissionError("商品、原图授权或生图服务已变化，请重新发起")
