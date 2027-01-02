"""Explicit personal practices. Suggestions only retain an allowlist of structural choices."""

import re
from uuid import uuid4

from fastapi import HTTPException
from .catalog import load, save
from .database import now_iso

TYPES = ("writing", "meeting", "launch")
STRUCTURE = {
    "产品识别": "先写产品识别要点",
    "推荐话术": "加入一段可直接使用的销售话术",
    "使用方法": "分步说明使用方法",
    "注意事项": "单列注意事项",
    "核价": "交付前复核最新核准价，不固定具体价格",
    "规格": "核对规格与单位",
    "结论": "先写结论",
    "负责人": "逐项列明责任人",
    "行动项": "列行动项并追溯原话",
    "待核实": "将待核实事项单独列出",
    "对比": "用表格展示差异",
    "建议": "给出可执行的建议",
    "截止": "明确截止时间",
    "用法": "分步说明使用方法",
}


def suggest(r):
    text = r.get("text") or ("行动项、负责人、截止、待核实" if r.get("minutes") else "")
    rules = list(dict.fromkeys(val for k, val in STRUCTURE.items() if k in text))
    if "pptx" in r["input"].get("formats", []):
        rules.append("培训内容按章节拆页")
    if "pdf" in r["input"].get("formats", []):
        rules.append("单页突出产品图与规格")
    if not rules:
        rules = ["先给结论，再写依据与待确认事项"]
    return "。".join(rules) + "。"


def clean(text):
    if re.search(
        r"(\d{6,}|[\d.]+\s*(?:元|美元|万元|人民币)|[¥￥$]\s*\d|客户姓名|联系人[：:]|[\w.-]+@[\w.-]+|https?://|(?:密钥|密码)[：:])",
        text,
        re.I,
    ):
        raise HTTPException(400, "请去掉实际价格、客户身份、链接或凭据，改用字段占位")
    parts = list(
        dict.fromkeys(
            x.strip()
            for x in re.split("[。；\n]+", text)
            if x.strip() and not re.match("^(这次|仅本次|今天)", x.strip())
        )
    )
    if not parts:
        raise HTTPException(400, "请填写可复用的规则，临时修改不会保存")
    return "。".join(parts)


def collection(db, uid):
    return load(db, "practices." + uid, [])


def match(db, uid, mode, goal):
    rows = [
        r
        for r in collection(db, uid)
        if r["mode"] == mode and r["active"] and r["keyword"] in goal
    ]
    if not rows:
        return load(db, "preference." + uid + "." + mode, {})
    return max(rows, key=lambda x: (len(x["keyword"]), x["updated"]))


def edit(db, uid, p):
    rows = collection(db, uid)
    selected = (
        next((x for x in rows if x["id"] == p.id), None)
        if p.id
        else next(
            (x for x in rows if x["mode"] == p.mode and x["keyword"] == p.keyword), None
        )
    )
    if p.action == "save":
        if (
            not p.keyword
            or len(p.keyword) > 24
            or any(ch in p.keyword for ch in "\n。；")
        ):
            raise HTTPException(400, "请输入 1–24 字通用任务关键词")
        if not selected:
            if len(rows) >= 100 or p.id:
                raise HTTPException(409, "模板已变化或达到 100 份，请先整理")
            selected = {"id": uuid4().hex}
            rows.append(selected)
        elif selected["rule"] != clean(p.rule) and selected["id"] != p.id:
            raise HTTPException(409, "已有同关键词模板，请选中原规则后确认修改")
        if any(
            x != selected and x["mode"] == p.mode and x["keyword"] == p.keyword
            for x in rows
            if "mode" in x
        ):
            raise HTTPException(409, "该关键词已使用")
        selected.update(
            rule=clean(p.rule),
            active=True,
            mode=p.mode,
            keyword=clean(p.keyword),
            updated=now_iso(),
        )
    elif not selected:
        raise HTTPException(404, "模板已删除")
    elif p.action == "delete":
        rows.remove(selected)
    else:
        selected.update(active=p.action == "enable", updated=now_iso())
    save(db, "practices." + uid, rows)
    return {"ok": True}
