"""Build a fresh authorized tool set each turn. Local skills never transmit business data."""

from datetime import date
from decimal import Decimal
from pathlib import Path
import json
import re

from fastapi import HTTPException
from .catalog import TEAMS, REGISTRY, available, policy, team_for, load
from .database import get_model_profile_config_by_id
from .enterprise import published, compose
from . import skill_guides

from .intent_rules import codes, finance_text, hr_answer, normalize, spec_matches

PRODUCTS = json.loads(Path(__file__).with_name("demo_products.json").read_text("utf8"))


def tools_for(conn, team, rules):
    guides = skill_guides.index(conn, team)
    return [
        cap
        for cap in REGISTRY.values()
        if cap.team == team
        and cap.key in rules["agent"]
        and cap.key in rules["manual"]
        and guides[cap.key]["enabled"]
        and available(conn, cap)
    ]


def agent_info(conn, uid):
    from tools.rag_chat.mcp_tools import list_chat_tools

    team = team_for(conn, uid)
    if team not in TEAMS:
        return None
    rules = policy(conn, team)
    company = published(conn)
    tools = tools_for(conn, team, rules)
    from .routers.users import user_knowledge_base_ids

    eligible = set(user_knowledge_base_ids(conn, uid)).intersection(
        rules.get("cloudBases", [])
    )
    guides = skill_guides.index(conn, team)
    return dict(
        extras=[
            k
            for k in (
                "RECOMMENDED_QUESTIONS",
                "CONVERSATION_SUMMARY",
                "AGENT_CONTEXT_COMPACTION",
                "AGENT_MEMORY_EXTRACTION",
            )
            if company.get("prompts", {}).get(k)
        ],
        enterpriseName=company["name"],
        enterpriseVersion=company["version"],
        name=rules["name"],
        version=rules["version"],
        planning=rules.get("planning", False),
        cloud=bool(
            rules["cloud"]
            and eligible
            and all(
                rules.get("approved", {}).get(k) == v
                for k, v in document_versions(conn, eligible).items()
            )
        ),
        tools=[
            dict(
                key=t.key,
                name=t.name,
                skill=t.skill,
                mode=t.mode,
                workflows=t.workflows,
                guideTitle=guides[t.key]["title"],
                example=skill_guides.active(conn, t.key)["example"],
                guideVersion=guides[t.key]["version"],
            )
            for t in tools
        ],
        mcp=[
            dict(
                server=t["server_id"],
                name=t["name"],
                label=t["server_name"] + " / " + t["name"],
                fields=list(t["inputSchema"].get("properties", {}))[:15],
            )
            for t in list_chat_tools(conn, uid)
            if isinstance(t["inputSchema"], dict)
        ],
    )


def guard(conn, uid, team, revision, scope=(), *, enterprise_version=None):
    from .routers.users import user_knowledge_base_ids

    if (
        enterprise_version is not None
        and published(conn)["version"] != enterprise_version
    ):
        raise PermissionError("企业助手已更新，请重新提问")
    if team_for(conn, uid) != team or policy(conn, team)["version"] != revision:
        raise PermissionError("部门或助手权限已更新，请重新提问")
    if scope and not set(scope).issubset(user_knowledge_base_ids(conn, uid)):
        raise PermissionError("知识库权限已变更")


def document_versions(conn, bases):
    return {
        key: [
            list(r)
            for r in conn.execute(
                """SELECT id,file_hash,active_index_version
            FROM knowledge_documents WHERE knowledge_base_id=? ORDER BY id""",
                (key,),
            )
        ]
        for key in bases
    }


def attach_agent(conn, uid, model, scope):
    team = team_for(conn, uid)
    if team not in TEAMS:
        return "", lambda: None
    rules = policy(conn, team)
    company = published(conn)
    guides = skill_guides.index(conn, team)

    def check():
        if guides != skill_guides.index(conn, team):
            raise PermissionError("技能手册已更新，请重新提问")
        guard(
            conn,
            uid,
            team,
            rules["version"],
            scope,
            enterprise_version=company["version"],
        )
        current = policy(conn, team)
        if (
            not current["cloud"]
            or not set(scope).issubset(current.get("cloudBases", []))
            or any(
                current.get("approved", {}).get(k) != v
                for k, v in document_versions(conn, scope).items()
            )
        ):
            raise PermissionError("知识库文档版本已变化，请管理员重新审核")

    if not rules["cloud"] or not set(scope).issubset(rules.get("cloudBases", [])):
        raise PermissionError("当前资料未获云端问答授权，请使用部门助手")
    check()
    tools = tools_for(conn, team, rules)
    instruction = compose(company, rules, tools, "cloud")

    def fallback():
        check()
        target = load(conn, "fallback", {}).get(model.get("profileId"))
        if target:
            backup = get_model_profile_config_by_id(conn, target)
            if backup["purpose"] in {"default", "text", "demo"} and backup[
                "profileId"
            ] != model.get("profileId"):
                return backup
        return None

    model["_fallback"] = fallback
    return instruction, check


def product_candidates(text):
    text = normalize(text)
    ids = codes(text)
    if ids:
        items = [p for code in ids for p in PRODUCTS if code in (p["sku"], p["code"])]
    else:
        items = [p for p in PRODUCTS if p["name"] in text or p["name"][-3:] in text]
    return list({p["sku"]: p for p in items}.values())


def matching_products(text):
    text = normalize(text)
    return [p for p in product_candidates(text) if spec_matches(p, text)]


def product_answer(text):
    items = matching_products(text)
    if not items:
        return "虚拟产品库未匹配具体规格。请输入三位编号，例如 001、002、003 或 004。"
    return "以下均为虚拟资料，不可作为真实商品承诺。\n" + "\n".join(
        f"{p['sku']} · {p['name']} · {p['spec']}\n使用：{p['use']} 注意：{p['caution']}"
        for p in items
    )


def finance_answer(text):
    text = finance_text(text)
    dates = re.findall(r"\d{4}-\d\d-\d\d", text)
    if "账龄" in text or "逾期" in text:
        if len(dates) != 2:
            return "请按到期日、截止日的顺序输入，例如：账龄 2026-01-01 至 2026-02-01。批量核算请用财务工具。"
        try:
            if re.search(r"(?:截止|截至|统计日).*?\d{4}.*?到期", text):
                dates.reverse()
            due, cutoff = map(date.fromisoformat, dates)
        except ValueError:
            return "日期无效，请检查年月日。"
        if due > cutoff:
            return "截至该日尚未到期，逾期天数为 0。"
        days = (cutoff - due).days
        bucket = next(
            name
            for upper, name in [
                (0, "未逾期"),
                (30, "1–30 天"),
                (60, "31–60 天"),
                (90, "61–90 天"),
                (9999999, "91 天以上"),
            ]
            if days <= upper
        )
        return f"按自然日计算，逾期 {days} 天，账龄区间为 {bucket}。到期日当天按 0 天计算。"
    if re.search(r"美元|美金|欧元|港币|港元|日元|usd|eur|hkd|[$€]|万|亿|千|折扣", text):
        return "请先确认币种和单位。仅支持同币种、以元为单位的虚拟算例，未计算差额。"
    text = re.sub(
        r"(?<![\d,])(\d{1,3}(?:,\d{3})+)(?![\d,])",
        lambda m: m[0].replace(",", ""),
        text,
    )
    amounts = re.findall(
        r"(应收|实收)\s*[:：]?\s*[¥￥]?(-?\d{1,12}(?:\.\d{1,2})?)(?![\d.万亿]|,\d)",
        text,
    )
    if len(amounts) == 1 and len(re.findall("实收|应收", text)) == 1:
        missing = "实收" if amounts[0][0] == "应收" else "应收"
        return (
            f"还缺{missing}金额。请在同一条消息中提供虚拟应收和实收金额，未计算差额。"
        )
    if (
        len(amounts) == 2
        and len(dict(amounts)) == 2
        and len(re.findall("实收|应收", text)) == 2
    ):
        data = dict(amounts)
        diff = Decimal(data["实收"]) - Decimal(data["应收"])
        label = "多收" if diff > 0 else "少收" if diff < 0 else "一致"
        return f"实收 {data['实收']} 元 − 应收 {data['应收']} 元 = {diff:.2f} 元，结果为{label}。请核对退款和手续费。"
    return "请输入同币种的虚拟算例，例如「应收 120.50 实收 100」。多笔流水、退款或真实账表请在财务工具中本地核对。"


def run_local(conn, team, rules, text, preview=False, selected=None):
    tools = tools_for(conn, team, rules)
    guides = skill_guides.index(conn, team)
    text = text.strip().lower()
    cap = next(
        (t for t in tools if skill_guides.matches(t, guides[t.key], text)),
        None,
    )
    if selected:
        cap = next((t for t in tools if t.key == selected), None)
    if not cap and re.fullmatch(r"\d{3}(-[a-z0-9]+)?", text):
        cap = next((t for t in tools if t.key == "products"), None)
    if not cap:
        default = {
            "commerce": "我可以协助你查找产品、核对经营信息或选择合适的操作入口。",
            "finance": "我可以协助核对差额与账龄。请勿发送客户资料或真实账表。",
            "hr": "我可以说明员工入职、调岗与停用步骤，不会代你更改账号。",
        }[team]
        detail = (
            "\n当前可用：" + "、".join(t.name for t in tools)
            if tools
            else "\n当前未开放工具。"
        )
        return dict(answer=default + detail, tool=None)
    if cap.key == "products":
        answer = product_answer(text)
    elif cap.key == "finance":
        answer = finance_answer(text)
    elif cap.key == "users":
        answer = hr_answer(text)
    elif cap.key in {"commerce", "personalShop", "support"}:
        if preview:
            answer = "试用模式仅展示工具选择，不读取业务数据。" + cap.skill
        elif cap.key == "commerce":
            shops = conn.execute(
                "SELECT count(*) FROM commerce_shops WHERE enabled=1"
            ).fetchone()[0]
            competitors = conn.execute(
                "SELECT count(*) FROM commerce_competitors WHERE enabled=1"
            ).fetchone()[0]
            answer = f"当前已启用 {shops} 个店铺、{competitors} 个竞品监测对象。"
            if re.search("库存|同步|经营概况|运营概况", text):
                row = conn.execute("""SELECT count(*) AS stores, sum(i.item_count) AS items,
                    min(i.captured_at) AS oldest, max(i.captured_at) AS newest
                    FROM commerce_shops s JOIN commerce_inventory_snapshots i
                    ON s.id=i.shop_id AND s.snapshot_id=i.id WHERE s.enabled=1""").fetchone()
                if row["stores"]:
                    answer += f"\n当前库存快照覆盖 {row['stores']}/{shops} 家店，按店累计 {row['items']} 条商品记录。采集时间 {row['oldest']} 至 {row['newest']}。这是快照，不能据此承诺实时可售数量。"
                else:
                    answer += "\n已启用店铺暂无库存快照，无法确认库存。请在电商运营中检查店铺连接与同步状态。"
            if "竞品" in text and re.search("价格|采集|监测", text):
                stamp = conn.execute("""SELECT max(o.checked_at) FROM commerce_price_observations o
                    JOIN commerce_competitors c ON c.id=o.competitor_id WHERE c.enabled=1""").fetchone()[
                    0
                ]
                answer += "\n" + (
                    f"最近一次竞品检查在 {stamp}，请打开电商运营核对采集结果和可比规格。"
                    if stamp
                    else "暂无已启用竞品的价格检查记录。"
                )
        elif cap.key == "support":
            n = conn.execute(
                "SELECT count(*) FROM support_sessions WHERE status='waiting'"
            ).fetchone()[0]
            answer = f"模拟接待目前有 {n} 个会话等待人工处理。"
        else:
            n = conn.execute(
                "SELECT count(*) FROM personal_shop_orders WHERE status='pending'"
            ).fetchone()[0]
            answer = f"个人店当前有 {n} 笔待处理订单。请进入试款工作台核实。"
    else:
        answer = cap.skill + "。请在工具内确认后执行，本次未提交任务。"
    return dict(answer=answer, tool=dict(key=cap.key, name=cap.name, mode=cap.mode))


def plan_skill(conn, uid, team, rules, text, company):
    from tools.model_provider.service import generate_text, ModelProviderError
    from .routers.users import public_chat_settings_dict
    from .chat_limits import chat_slot, ChatLimitError, StorageUnavailable
    from .catalog import save
    from .database import now_iso

    if not rules.get("planning", False):
        raise HTTPException(403, "管理员未启用模型选用技能")
    if (
        re.search(
            r"@|\d{6,}|手机号|身份证|工资|薪资|银行账号|银行卡|客户姓名|密钥", text
        )
        or len(text) > 300
    ):
        raise HTTPException(400, "仅可使用简短的公开问题，实际业务数据请在原工具处理")
    tools = tools_for(conn, team, rules)
    if not tools:
        return None
    settings = public_chat_settings_dict(conn)
    mid = settings["modelProfileId"] or next((m["id"] for m in settings["models"]), "")
    if not mid:
        raise HTTPException(503, "未配置对话模型")
    config = get_model_profile_config_by_id(conn, mid)

    def check():
        guard(conn, uid, team, rules["version"], enterprise_version=company["version"])

    def fallback():
        check()
        target = load(conn, "fallback", {}).get(mid)
        if target and target != mid:
            backup = get_model_profile_config_by_id(conn, target)
            if backup["purpose"] in {"default", "text", "demo"}:
                return backup
        return None

    config["_fallback"] = fallback
    config["_skill_planning"] = True
    system = compose(company, rules, tools, "planning")
    menu = [dict(id=c.key, skill=c.skill) for c in tools]
    try:
        with chat_slot(conn, uid):
            check()
            value = generate_text(
                json.dumps(dict(tools=menu, question=text), ensure_ascii=False),
                config=config,
                system=system,
            ).strip()
            check()
            # Accept a legacy single id. Never interpret model-provided arguments.
            allowed = {c.key for c in tools}
            try:
                proposed = [value] if value in allowed else json.loads(value)
            except ValueError:
                proposed = []
            selected = (
                proposed
                if (
                    isinstance(proposed, list)
                    and len(proposed) <= 3
                    and all(isinstance(k, str) and k in allowed for k in proposed)
                    and len(set(proposed)) == len(proposed)
                )
                else []
            )
            conn.execute("BEGIN IMMEDIATE")
            check()
            history = load(conn, "decision." + uid, [])
            save(
                conn,
                "decision." + uid,
                [
                    dict(
                        department=team,
                        enterpriseVersion=company["version"],
                        version=rules["version"],
                        at=now_iso(),
                        tool=selected[0] if selected else None,
                        plan=selected,
                    ),
                    *history,
                ][:100],
            )
            return selected
    except ChatLimitError as exc:
        raise HTTPException(429, str(exc)) from None
    except (StorageUnavailable, ModelProviderError):
        raise HTTPException(503, "模型暂不可用，可关闭模型选择后使用本地技能") from None


def local_request(conn, request, text, planning=False, context=None, mcp=None):
    from .agent_turn import Turn

    uid = request.state.user_id
    team = team_for(conn, uid)
    if team not in TEAMS:
        raise HTTPException(403, "请使用已分配部门的员工账号")
    rules = policy(conn, team)
    try:
        turn = Turn(conn, uid, team, rules)
        if text.strip().startswith("查内部产品") and (planning or mcp):
            raise HTTPException(400,"内部产品仅支持本地查询")
        if planning and mcp:
            raise HTTPException(400, "模型选择和手动 MCP 查询请分开执行")
        selected = (
            plan_skill(conn, uid, team, rules, text, turn.company) if planning else None
        )
        result = turn.run(text, selected, context, mcp)
        turn.check()
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    return dict(
        **result,
        guides=turn.loaded,
        choices=turn.choices,
        intent=turn.intent,
        name=rules["name"],
        version=rules["version"],
        enterpriseName=turn.company["name"],
        enterpriseVersion=turn.company["version"],
    )
