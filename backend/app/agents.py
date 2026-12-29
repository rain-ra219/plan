"""Build a fresh authorized tool set each turn. Local skills never transmit business data."""

from datetime import date
from decimal import Decimal
import json
import re

from fastapi import HTTPException
from .catalog import TEAMS, REGISTRY, available, policy, team_for, load, normalize_policy, defaults
from .database import get_model_profile_config_by_id
from .enterprise import published, compose
from . import skill_guides

from .intent_rules import codes, finance_text, hr_answer, normalize, spec_matches


def tools_for(conn, team, rules, guides=None):
    if guides is None:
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
    guides = skill_guides.index(conn, team)
    tools = tools_for(conn, team, rules, guides)
    from .routers.users import user_knowledge_base_ids

    eligible = set(user_knowledge_base_ids(conn, uid)).intersection(rules["cloudBases"]) if rules["cloud"] else set()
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


def guard(conn, uid, team, revision, scope=(), *, enterprise_version=None, guides=None):
    """Read the identity and published grants at one consistent point per check."""
    from .routers.users import user_knowledge_base_ids

    row = conn.execute(
        """SELECT p.value AS rules, e.value AS company, g.value AS guides
           FROM users u
           LEFT JOIN app_settings p ON p.key=?
           LEFT JOIN app_settings e ON e.key='plan.v11.enterprise.active'
           LEFT JOIN app_settings g ON g.key=?
           WHERE u.id=? AND u.enabled=1 AND u.role='user' AND u.department=?""",
        ("plan.v11.published." + team, "plan.v11.guides.index." + team, uid, team),
    ).fetchone()
    if not row:
        raise PermissionError("账号或部门已变更，请重新提问")
    current = normalize_policy(team, json.loads(row["rules"])) if row["rules"] else defaults(team)
    if current["version"] != revision:
        raise PermissionError("部门或助手权限已更新，请重新提问")
    if enterprise_version is not None and json.loads(row["company"] or "{}").get("version", 1) != enterprise_version:
        raise PermissionError("企业助手已更新，请重新提问")
    if guides is not None and guides != skill_guides.from_index(team, json.loads(row["guides"] or "{}")):
        raise PermissionError("技能手册已更新，请重新提问")
    if scope and not set(scope).issubset(user_knowledge_base_ids(conn, uid)):
        raise PermissionError("知识库权限已变更")
    return current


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
        current = guard(
            conn,
            uid,
            team,
            rules["version"],
            scope,
            enterprise_version=company["version"], guides=guides,
        )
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
    tools = tools_for(conn, team, rules, guides)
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
    from .product_catalog import PRODUCTS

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


def no_intent(team, tools):
    default = {
        "commerce": "请告诉我你想处理的电商业务，我会根据当前授权选择工具。",
        "finance": "我可以协助核对差额与账龄。请勿发送客户资料或真实账表。",
        "hr": "我可以说明入职、调岗与停用步骤，不会代你更改账号。",
    }[team]
    names = "、".join(t.name for t in tools)
    return default + ("\n当前可用：" + names if names else "\n当前未开放工具。")


def skill_answer(cap, text):
    handler = {"products": product_answer, "finance": finance_answer, "users": hr_answer}.get(cap.key)
    if handler:
        return handler(text)
    return cap.skill + ("。" if cap.workflows else "。请在工具内确认后执行，本次未提交任务。")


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
        action=turn.action,
        intent=turn.intent,
        name=rules["name"],
        version=rules["version"],
        enterpriseName=turn.company["name"],
        enterpriseVersion=turn.company["version"],
    )
