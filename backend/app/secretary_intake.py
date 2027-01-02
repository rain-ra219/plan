"""Read-only intent routing. Every actual request still goes through the paid preview."""

import re
from datetime import datetime, timedelta
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from .database import get_conn, BEIJING_TZ
from . import work_items as work
from .secretary_runs import person, bases
from .secretary_preferences import match

router = APIRouter(prefix="/api/auth/secretary")


class Goal(BaseModel):
    goal: str = Field(min_length=1, max_length=1500)
    task: str = ""


def wants(text, pattern):
    for clause in re.split("[，。；、,;\\n]", text):
        if re.search(pattern, clause, re.I) and not re.search(
            r"(?:不要|无需|不需要|免做|不做|暂缓|跳过|别做|不用|取消|不生成)", clause
        ):
            return True
    return False


def when(text):
    m = re.search(
        r"(今天|明天|明早|后天|今晚|明晚|今早)(上午|下午|晚上|早上|早晨|中午)?\s*(\d{1,2}|[一二三四五六七八九十]{1,3})(?:点|时|[:：])(?:(半|\d{1,2})分?)?",
        text,
    )
    if not m:
        return ""
    day, period, n, mm = m.groups()
    if n.isdigit():
        hour = int(n)
    else:
        digits = "零一二三四五六七八九"
        if "十" in n:
            left, right = n.split("十", 1)
            if len(left) > 1 or len(right) > 1 or "十" in right:
                return ""
            hour = (digits.index(left) if left else 1) * 10 + (
                digits.index(right) if right else 0
            )
        elif len(n) == 1:
            hour = digits.index(n)
        else:
            return ""
    if (period in ("下午", "晚上", "中午") or "晚" in day) and hour < 12:
        hour += 12
    minute = 30 if mm == "半" else int(mm or 0)
    if not 0 <= hour < 24 or minute >= 60:
        return ""
    d = datetime.now(BEIJING_TZ) + timedelta(
        days=2 if day == "后天" else int(day.startswith("明"))
    )
    return d.replace(hour=hour, minute=minute, second=0, microsecond=0).strftime(
        "%Y-%m-%dT%H:%M"
    )


@router.post("/understand")
def understand(p: Goal, request: Request):
    with get_conn() as db:
        me, _ = work.identity(db, request)
        me = person(db, me["id"])
        task = None
        if p.task:
            task = work.get_task(work.read_all(db), me, p.task)
            work.require(
                task["assignee"] == me["id"]
                and not task.get("direct")
                and task["status"] in ("pending", "active", "returned")
            )
        goal = p.goal.strip()
        source = goal + ("\n" + task["criteria"] if task else "")
        meeting = not task and wants(goal, "会议纪要|会议行动项|会议记录|例会纪要")
        quote = not meeting and wants(goal, "报价表|核价|报价单|报价核算")
        hero = not meeting and wants(source, "主图|商品图")
        detail = not meeting and wants(source, "详情图|详情页|详情长图")
        mode = (
            "meeting"
            if meeting
            else "launch"
            if hero or detail or wants(goal, "上架|新品")
            else "writing"
        )
        missing = []
        notes = []
        if quote and (hero or detail or wants(goal, "培训|单页|ppt|PDF")):
            notes.append("建议把报价拆为独立任务，本次先做不依赖价格的内容。")
            quote = False
        if quote and not task:
            missing.append("选择有核准记录的组织任务，未核价时会先等待。")
        if meeting:
            missing.append("请确认会议原文，只有能核对到原话的事项才允许派单。")
        demo = "虚拟" in goal
        sku = ""
        name = ""
        if not meeting and not quote:
            from .agents import tools_for
            from .catalog import policy, TEAMS

            team = me["department"]
            if me["orgRole"] == "admin" or (
                team in TEAMS
                and any(
                    x.key == "products" for x in tools_for(db, team, policy(db, team))
                )
            ):
                if demo:
                    from .product_catalog import PRODUCTS

                    products = PRODUCTS
                else:
                    from .product_archive import read, visible

                    products = visible(read(db))
                candidates = [
                    x
                    for x in products
                    if x["sku"].lower() in source.lower() or x["name"] in source
                ]
                if not candidates:
                    candidates = [
                        x
                        for x in products
                        if len(x["name"]) >= 4 and x["name"][:4] in goal
                    ]
                if len(candidates) == 1:
                    sku, name = candidates[0]["sku"], candidates[0]["name"]
                    notes.append(f"已匹配{name}（{sku}），请核对是否为本次使用的规格。")
                elif len(candidates) > 1:
                    missing.append("商品存在多个规格，请选择本次使用的 SKU。")
            if not sku and (hero or detail):
                missing.append("需产品 SKU 或可公开的外观资料。")
        available = bases(db, me) if name else {}
        hits = []
        for bid, title in available.items():
            if db.execute(
                """SELECT 1 FROM knowledge_chunks c JOIN knowledge_documents d ON c.document_id=d.id
             WHERE c.knowledge_base_id=? AND d.knowledge_base_id=? AND d.status='ready' AND instr(c.content,?)>0 LIMIT 1""",
                (bid, bid, name[:4]),
            ).fetchone():
                hits.append((bid, title))
        if len(hits) == 1:
            notes.append("已找到授权资料库「" + hits[0][1] + "」，预览可核对摘录。")
        due = when(goal)
        if task:
            limit = task["due"][:16]
            if due and due > limit:
                notes.append(
                    "要求晚于原任务期限，已沿用较早的组织期限。如需改期请先协调。"
                )
                due = ""
            notes.append(
                "组织截止 " + limit.replace("T", " ") + "，未指定更早时间时自动沿用。"
            )
        if wants(goal, "调研|小红书"):
            notes.append("市场调研未接入本次执行，不能据此生成竞品或销量结论。")
        saved = match(db, me["id"], mode, goal)
        if saved and saved.get("active") and not quote:
            notes.append("已匹配本人确认过的工作规则。")
        plan = (
            ["核对原任务和核准版", "本地计算数量与单价", "检查总金额并保存 Excel"]
            if quote
            else (
                ["提取决定和原话", "生成纪要，等你核准派发"]
                if meeting
                else ["整理要求与授权资料", "撰写并核对正文"]
                + (["依据已确认的包装生成主图"] if hero else [])
                + (["制作详情图"] if detail else [])
                + ["生成私人文件，等你确认"]
            )
        )
        return dict(
            mode=mode,
            quote=quote,
            hero=hero and not quote,
            detail=detail and not quote,
            demo=demo,
            sku=sku,
            base=hits[0][0] if len(hits) == 1 else "",
            keyword=name[:4] if len(hits) == 1 else "",
            pdf=not quote and wants(source, "单页|pdf"),
            slides=not quote and wants(source, "培训|演示|ppt"),
            due=due,
            steps=plan,
            missing=missing,
            notes=notes,
        )
