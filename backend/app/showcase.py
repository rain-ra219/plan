"""Bounded, read-only commerce rehearsal. Never accepts an external tool endpoint."""

import json
import re
from pathlib import Path
from time import monotonic

from fastapi import HTTPException
from pydantic import BaseModel, Field
from .chat_context import rounds_for
from .catalog import policy
from .database import get_model_profile_config_by_id

TOOLS = {"track": "查虚拟运单", "rules": "查售后制度", "draft": "拟客户回复"}
NUMBER = re.compile(r"(?<![a-z0-9])DEMO[0-9]{6}(?![a-z0-9])", re.I)


class Memory(BaseModel):
    number: str = Field(default="", pattern=r"^(DEMO[0-9]{6})?$")
    style: str = Field(default="标准", pattern="^(标准|精简|温和|英文)$")
    task: str = Field(default="查询", pattern="^(查询|回复|制度)$")


class Rehearsal(BaseModel):
    question: str = Field(min_length=1, max_length=180)
    history: list[Memory] = Field(default_factory=list, max_length=5)
    model: bool = False


def authorize(conn, uid, model):
    user = conn.execute(
        "SELECT role,department,enabled FROM users WHERE id=?", (uid,)
    ).fetchone()
    if not user or not user["enabled"]:
        raise HTTPException(403, "账号不可用")
    if user["role"] == "admin":
        return
    if user["department"] != "commerce" or (
        model and not policy(conn, "commerce")["planning"]
    ):
        raise HTTPException(403, "当前部门未授权此演练模式")


def plan(conn, text, history):
    from .routers.users import public_chat_settings_dict
    from tools.model_provider.service import generate_text

    settings = public_chat_settings_dict(conn)
    mid = next(
        (
            m["id"]
            for purpose in ("demo", "default")
            for m in settings["models"]
            if m["purpose"] == purpose
        ),
        settings["modelProfileId"],
    )
    cfg = get_model_profile_config_by_id(conn, mid)
    cfg["_demo_plan"] = True
    result = generate_text(
        json.dumps(
            {
                "question": text,
                "history": [h.model_dump() for h in history],
                "tools": TOOLS,
            },
            ensure_ascii=False,
        ),
        config=cfg,
        system='只输出JSON对象，格式 {"steps":["track","rules","draft"],"style":"标准"}。'
        "只查物流用track，问制度用track和rules，客户回复或修改措辞用全部三步。"
        "当用户只给单号时延续上轮任务。风格选标准、精简、温和、英文。无关请求steps为空。",
    )
    obj = json.loads(result.removeprefix("```json").removesuffix("```").strip())
    if not isinstance(obj, dict) or obj.get("steps") not in (
        [],
        ["track"],
        ["track", "rules"],
        list(TOOLS),
    ):
        raise ValueError("invalid plan")
    if obj.get("style") not in ("标准", "精简", "温和", "英文"):
        raise ValueError("invalid style")
    return obj["steps"], obj["style"]


def local(text, last):
    style = last.style
    for key, pattern in [
        ("精简", "短|精简|简洁|一句"),
        ("温和", "温柔|温和|客气|安抚|委婉"),
        ("英文", "英文|英语"),
        ("标准", "中文|标准"),
    ]:
        if re.search(pattern, text):
            style = key
    if re.search("只查|不要回复|不用回复|只看物流", text):
        return ["track"], style
    if re.search("回复|话术|回客户|短|温和|安抚|精简|英文|中文|委婉|一句|客气", text):
        return list(TOOLS), style
    if re.search("制度|依据|规定|条款|怎么处理", text):
        return ["track", "rules"], style
    if NUMBER.search(text) or re.search("物流|快递|到哪|运单|进度", text):
        if not re.search("物流|快递|到哪|进度", text) and last.task != "查询":
            return list(TOOLS)[: 2 if last.task == "制度" else 3], style
        return ["track"], style
    return [], style


def lookup(number):
    from erp_mcp.server import handle_rpc

    result = handle_rpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "get_shipment_tracking",
                "arguments": {"tracking_number": number},
            },
        }
    )
    return result["result"]["content"][0]["text"]


def compose(status, style, copy):
    if style == "英文":
        return {
            "运输异常": "Sorry for the delay. There is a transit exception. We need to check with the carrier and will update you once confirmed.",
            "已签收": "Tracking shows delivery. Please check with your household or pickup point. If still missing, please request proof of delivery from the carrier.",
            "等待派送": "Your parcel has reached the Guangzhou sorting center and is awaiting delivery. Please watch for tracking updates.",
        }[status]
    if style == "精简":
        return {
            "运输异常": "抱歉，运输出现异常，需向承运商核实后再反馈。",
            "已签收": "显示已签收，若未收到请先核对代收情况。",
            "等待派送": "已到广州分拨中心，正在等待派送。",
        }[status]
    return (
        "您好，非常理解您焦急的心情，给您添麻烦了。"
        if style == "温和"
        else "您好，很抱歉让您久等了。"
        if status == "运输异常"
        else "您好，"
    ) + copy


def run(conn, uid, payload):
    from tools.model_provider.breaker import ModelProviderError

    authorize(conn, uid, payload.model)
    limit = rounds_for(conn)
    history = payload.history[-limit:]
    last = history[-1] if history else Memory()
    text = payload.question.strip()
    numbers = NUMBER.findall(text)
    rest = NUMBER.sub("", text)
    if len(numbers) > 1 or re.search(r"\d{4}|@|DEMO|密钥|密码", rest, re.I):
        raise HTTPException(
            422, "仅支持一个虚拟单号，例如 DEMO000003。请勿输入真实资料。"
        )
    if re.search("取消|先别查|不要查|不查|停止", text):
        return dict(
            answer="已停止查询并清空本次任务。",
            steps=[],
            history=[],
            source="本地",
            limit=limit,
        )
    number = numbers[0].upper() if numbers else last.number
    steps = []

    def timed(label, fn):
        start = monotonic()
        value = fn()
        steps.append(dict(label=label, ms=round((monotonic() - start) * 1000)))
        return value

    if payload.model:
        try:
            selected, style = timed("模型规划", lambda: plan(conn, text, history))
        except (ModelProviderError, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(
                503, "模型未返回可用计划，本轮未执行。可切换本地规则继续。"
            ) from exc
        authorize(conn, uid, True)
    else:
        selected, style = timed("本地规划", lambda: local(text, last))
    state = Memory(
        number=number,
        style=style,
        task={0: "查询", 1: "查询", 2: "制度", 3: "回复"}[len(selected)],
    )

    def finish(answer, **extras):
        # Keep only explicit references. A follow-up cannot renew an old waybill forever.
        item = state.model_copy(
            update={"number": numbers[0].upper() if numbers else ""}
        )
        return dict(
            answer=answer,
            steps=steps,
            history=[*history, item][-limit:],
            limit=limit,
            source="模型规划" if payload.model else "本地规则",
            **extras,
        )

    if not selected:
        return finish("可查询虚拟物流、查售后规定或起草回复。")
    number = (
        numbers[0].upper()
        if numbers
        else next((h.number for h in reversed(history) if h.number), "")
    )
    if not number:
        return finish("请补充虚拟运单号，例如 DEMO000003。")
    fact = timed(TOOLS["track"], lambda: lookup(number))
    if "未找到" in fact or "rules" not in selected:
        return finish(fact)

    def retrieve():
        rules = json.loads(
            Path(__file__).with_name("aftercare.json").read_text("utf-8")
        )
        return next(((key, *v) for key, v in rules.items() if key in fact), None)

    match = timed(TOOLS["rules"], retrieve)
    if not match:
        return finish(fact + "\n暂无匹配制度，需人工复核。")
    status, article, clause, copy = match
    evidence = fact + "\n《虚拟售后制度》" + article + " · " + clause
    if "draft" not in selected:
        return finish(evidence)
    draft = timed(TOOLS["draft"], lambda: compose(status, style, copy))
    return finish(draft, evidence=evidence)
