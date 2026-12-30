"""Bounded department turn. Only public catalog identifiers can cross turns."""

import json
import re
import time

from fastapi import HTTPException

from .intent_rules import (
    ALIASES,
    PACK,
    codes,
    finance_text,
    normalize,
    requested,
    size,
    spec_matches,
)
from .agents import guard, matching_products, product_candidates, skill_answer, no_intent, tools_for
from .catalog import available, REGISTRY
from .enterprise import published
from . import skill_guides
from .workflow_registry import WorkflowRegistryError, ensure_workflow_available

MAX_STEPS = 5
TURN_SECONDS = 20
ORDINAL = re.compile(r"第([一二三四五六七八九1-9])(?:个|款|种|项|条|件)?")


def explain_intent(text, tools, guides, selected=None, context=None):
    """Shared by live local turns and the administrator's offline exercise."""
    text, excluded = requested(normalize(text))
    ids = codes(text)

    def terms(k, cap):
        return (
            cap.name,
            *cap.triggers,
            guides[k]["title"],
            *guides[k]["triggers"],
            *ALIASES.get(k, ()),
        )

    blocked = {
        k
        for k, cap in tools.items()
        if any(w and w.casefold() in excluded for w in terms(k, cap))
    }
    matches = {
        k: list(
            dict.fromkeys(
                word
                for word in terms(k, cap)
                if word and word.casefold() in text.casefold()
            )
        )
        for k, cap in tools.items()
    }
    keys = [k for k, cap in tools.items() if matches[k]]
    keys.sort(key=lambda k: min(text.find(w.casefold()) for w in matches[k]))
    if selected and text:
        keys = list(dict.fromkeys(keys + [k for k in selected if k in tools]))
    keys = [k for k in keys if k not in blocked or matches[k]]
    follow = context and (
        size(text)
        or PACK.search(text)
        or re.search("第.|这个|这款|它|上一款|用法|怎么用|能发|注意事项|补充装", text)
    )
    resume = (
        context
        and context.pendingImage
        and (
            ORDINAL.search(text)
            or size(text)
            or PACK.search(text)
            or (ids and ids[0].startswith(context.code + "-"))
        )
        and not re.search("取消|不要|不用|先别|暂不", excluded)
        and "mainImage" not in blocked
        and not (ids and ids[0].split("-")[0] != context.code)
        and "mainImage" in tools
        and "products" in tools
        and all(p["code"] == context.code for p in product_candidates(text))
        and context.imageVersion == guides["mainImage"]["version"]
    )
    if resume and "mainImage" not in keys:
        keys.append("mainImage")
    if (
        "products" in tools
        and "products" not in blocked
        and ("products" in keys or ids or follow or "mainImage" in keys)
    ):
        keys = ["products"] + [k for k in keys if k != "products"]
    result = []
    for k in keys:
        reasons = list(matches[k])
        if selected and k in selected:
            reasons.append("模型选择")
        if k == "products":
            if ids:
                reasons.append("款号 " + "、".join(ids))
            if follow and not ids:
                reasons.append("沿用本轮商品上下文")
            if "mainImage" in keys:
                reasons.append("主图需要先确认规格")
        if k == "mainImage" and resume:
            reasons.append("继续上次主图请求")
        result.append(dict(key=k, name=tools[k].name, reasons=reasons))
    return result


class Turn:
    preview = False

    def __init__(self, conn, uid, team, rules):
        self.conn, self.uid, self.team, self.rules = conn, uid, team, rules
        self.company = published(conn)
        self.guides = skill_guides.index(conn, team)
        self.loaded = []
        self.intent = []
        self.deadline = time.monotonic() + TURN_SECONDS
        self.seen = set()
        self.steps = []
        self.context = None
        self.shortcut = None
        self.answers = []
        self.choices = []
        self.action = None
        self.expected_tool = None
        self.remote_status = None

    def check(self):
        if time.monotonic() >= self.deadline:
            raise HTTPException(504, "本次处理超时，已停止后续步骤。请缩小查询范围。")
        return guard(
            self.conn,
            self.uid,
            self.team,
            self.rules["version"],
            enterprise_version=self.company["version"], guides=self.guides,
        )

    def allowed(self):
        return {c.key: c for c in tools_for(self.conn, self.team, self.check(), self.guides)}

    def execute(self, kind, key, label, action):
        """Common gate for catalog skills, dependent lookups, workflow checks and MCP."""
        if (kind, key) in self.seen or len(self.steps) >= MAX_STEPS:
            raise HTTPException(409, "已停止重复或超出上限的步骤，请拆分任务")
        self.seen.add((kind, key))
        # Recheck the current grant and only the requested workflow, not every
        # unrelated provider in the department for each step.
        rules = self.check()
        cap = REGISTRY.get(key) if kind != "mcp" else None
        if kind != "mcp" and (
            not cap or cap.team != self.team or key not in rules["manual"]
            or key not in rules["agent"] or not self.guides[key]["enabled"]
            or not available(self.conn, cap)
        ):
            raise PermissionError("工具授权已更新，请刷新后重试")
        started = time.monotonic()
        result = action()
        self.check()
        self.steps.append(
            dict(kind=kind, label=label, ms=int((time.monotonic() - started) * 1000))
        )
        return result

    def remote(self, query):
        from tools.rag_chat.mcp_tools import collect_mcp_sources, list_chat_tools
        from .mcp_client import McpClientError

        if self.team != "commerce" or not query.confirmed:
            raise PermissionError("当前部门未开放此查询")
        if len(json.dumps(query.arguments, ensure_ascii=False)) > 2048:
            raise HTTPException(400, "查询参数过长")

        def resolve():
            matches = [
                t
                for t in list_chat_tools(self.conn, self.uid)
                if (t["server_id"], t["name"]) == (query.server, query.name)
            ]
            if len(matches) != 1:
                raise PermissionError("只读查询未授权或已停用")
            return matches[0]

        tool = resolve()
        if self.expected_tool is not None and tool != self.expected_tool:
            raise PermissionError("物流工具配置已更改，已停止查询")
        try:
            sources = collect_mcp_sources(
                self.conn,
                [tool],
                decision=dict(
                    route="tool",
                    serverId=query.server,
                    toolName=query.name,
                    arguments=query.arguments,
                ),
                timeout=6,
            )
        except (ValueError, McpClientError, TimeoutError):
            raise HTTPException(422, "只读查询未完成，请核对参数或服务状态") from None
        if resolve() != tool:
            raise PermissionError("工具配置已更改，结果已丢弃")
        self.remote_status = sources[0].get("status") if sources else "failed"
        if not sources or self.remote_status == "input_required":
            return "请补全所需参数后重新确认查询，本轮已停止。"
        body = sources[0]["text"]
        return body[:4000] + ("…（结果已截断）" if len(body) > 4000 else "")

    def product(self, text, context):
        ordinal = ORDINAL.search(text)
        query = text
        ids = codes(text)
        if (
            context
            and context.pendingImage
            and ids
            and ids[0].startswith(context.code + "-")
            and (
                context.owner != self.uid
                or context.version != self.rules["version"]
                or context.enterpriseVersion != self.company["version"]
                or context.guideVersion != self.guides["products"]["version"]
            )
        ):
            raise PermissionError("账号或授权已变化，请重新指定产品编号")
        if len(ids) > 1:
            if len(ids) > 3:
                return "一次最多对比三个编号，请缩小范围。"
            groups = self.execute(
                "lookup",
                "products",
                "逐项核对虚拟编号",
                lambda: [matching_products(i) for i in ids],
            )
            if not all(groups):
                return (
                    "未找到虚拟编号 "
                    + "、".join(i for i, g in zip(ids, groups) if not g)
                    + "，请核对后再比较。"
                )
            if "mainImage" in [i["key"] for i in self.intent]:
                self.choices = [
                    dict(label=p["sku"], text=p["sku"] + " 准备主图")
                    for group in groups
                    for p in group
                ]
            return (
                self.skill("products", " ".join(ids), "对比虚拟产品规格")
                + "\n以上不能作为库存或报价依据。"
                + ("请选择一个规格再准备图片，未提交任务。" if self.choices else "")
            )
        if context and not ids and not product_candidates(text):
            if (
                context.owner != self.uid
                or context.guideVersion != self.guides["products"]["version"]
                or context.version != self.rules["version"]
                or context.enterpriseVersion != self.company["version"]
            ):
                raise PermissionError("账号或授权已变化，请重新指定产品编号")
            if context.sku and not any(
                p["sku"] == context.sku for p in matching_products(context.code)
            ):
                raise PermissionError("规格与产品编号不一致，请重新选择")
            query = (
                context.code
                if ordinal or size(text) or PACK.search(text)
                else context.sku or context.code
            )
        rows = self.execute(
            "lookup", "products", "查找虚拟产品", lambda: product_candidates(query)
        )
        if not rows:
            return "未匹配虚拟产品，请提供三位编号，如 001。"
        if len(rows) > 1:
            self.choices = [
                dict(label=p["sku"] + " · " + p["spec"], text=p["sku"]) for p in rows
            ]
        self.context = dict(
            owner=self.uid,
            guideVersion=self.guides["products"]["version"],
            version=self.rules["version"],
            enterpriseVersion=self.company["version"],
            code=rows[0]["code"],
            sku="",
        )
        if ordinal:
            value = ordinal[1]
            index = (
                int(value) - 1 if value.isdigit() else "一二三四五六七八九".index(value)
            )
            if index >= len(rows):
                return f"仅匹配到 {len(rows)} 个虚拟规格，请重新选择。"
            rows = [rows[index]]
        rows = [p for p in rows if spec_matches(p, text)]
        if not rows:
            return "仅匹配到其他规格，请核实容量与包装，未提交任务。"
        if len(rows) == 1:
            self.choices = []
            self.context["sku"] = rows[0]["sku"]
        # Only identifiers from the previous result may become lookup arguments.
        target = self.context["sku"] or self.context["code"]
        answer = self.skill("products", target, "读取规格与使用注意事项")
        if re.search("库存|现货|发货|能发|够不够|能卖|报价|售价", text):
            answer += "\n虚拟资料没有真实库存和售价，无法确认供货数量或承诺发货。"
        return answer

    def skill(self, key, text, title):
        cap = REGISTRY[key]
        answer = self.execute("skill", key, title, lambda: skill_answer(cap, text))
        self.shortcut = dict(key=key, name=cap.name, mode=cap.mode)
        return answer

    def workflow(self, cap, text):
        workflow = next((w for w in cap.workflows if w in text), cap.workflows[0])
        if "参考图生成主图" in text and "product-main-detail" in cap.workflows:
            workflow = "product-main-detail"
        if self.preview:
            return f"计划核对流程 {workflow}。演练不提交任务。"
        try:
            definition = ensure_workflow_available(self.conn, workflow)
        except WorkflowRegistryError:
            return "该流程暂不可用，未提交任务。"
        if workflow == "product-main-image" and self.context and self.context["sku"]:
            return "虚拟规格已核对，尚未执行，未提交任务。请用已发布的内部商品名称或 SKU 要求生成主图。"
        return f"{cap.skill}。已核对流程 {definition.workflow_id}，打开工具确认后再执行，本次未提交任务。"

    def run(self, text, selected=None, context=None, mcp=None):
        from .chat_context import rounds_for

        tools = self.allowed()
        rounds = rounds_for(self.conn)
        if context and context.age >= rounds:
            context = None
        if mcp:
            if self.preview:
                raise PermissionError("演练不开放外部工具")
            from .chat_limits import chat_slot, ChatLimitError, StorageUnavailable

            try:
                with chat_slot(self.conn, self.uid):
                    answer = self.execute(
                        "mcp",
                        (mcp.server, mcp.name),
                        "只读查询 · " + mcp.name,
                        lambda: self.remote(mcp),
                    )
            except ChatLimitError as exc:
                raise HTTPException(429, str(exc)) from None
            except StorageUnavailable:
                raise HTTPException(503, "查询准入暂不可用") from None
            return dict(answer=answer, steps=self.steps, tool=None, context=None, status=self.remote_status)
        if text.strip().startswith("查内部产品"):
            if self.preview or "products" not in tools:
                return dict(
                    answer="此入口未开放内部产品查询。",
                    steps=[],
                    context=None,
                    tool=None,
                )
            from .product_archive import read, visible

            term = text.strip()[5:].strip().casefold()

            def lookup():
                rows = visible(read(self.conn))
                return [
                    r
                    for r in rows
                    if term
                    in (r["code"].casefold(), r["sku"].casefold(), r["name"].casefold())
                ]

            self.intent = [
                dict(
                    key="products",
                    name=tools["products"].name,
                    reasons=["内部已发布档案"],
                )
            ]
            rows = self.execute("lookup", "products", "核对已发布内部规格", lookup)
            result = "\n\n".join(
                f"{r['name']} · {r['sku']} · {r['spec']}\n用法：{r['use']}\n注意：{r['caution']}"
                for r in rows[:10]
            )
            if len(rows) > 10:
                result += "\n仅展示前 10 条，请按 SKU 查询。"
            return dict(
                answer="内部资料 · 不代表实时库存\n" + result
                if result
                else "未找到内部档案，请输入完整产品编号、SKU 或名称。",
                plain=True,
                steps=self.steps,
                context=None,
                tool=None,
            )
        from .agent_actions import logistics_request

        logistics = logistics_request(self, text)
        if logistics:
            return dict(answer=logistics, steps=[], tool=None, context=None)
        self.intent = explain_intent(text, tools, self.guides, selected, context)
        text, excluded = requested(normalize(text))
        if self.team == "finance":
            text = finance_text(text)
        if not self.intent and excluded:
            return dict(
                answer="已跳过你排除的操作，本轮未调用工具。",
                steps=[],
                context=None,
                tool=None,
            )
        keys = [item["key"] for item in self.intent]
        for key in keys:
            cap = tools[key]
            workflow = bool(cap.workflows)
            combined = (
                key == "finance"
                and re.search("账龄|逾期", text)
                and re.search("实收|应收", text)
            )
            cost = 1 + int(bool(workflow)) + int(key == "products" or bool(combined))
            if len(self.steps) + cost > MAX_STEPS:
                self.answers.append("已到本轮步骤上限，请将其余任务单独提问。")
                break
            guide = skill_guides.active(self.conn, key)
            if not guide["enabled"] or guide["version"] != self.guides[key]["version"]:
                raise PermissionError("技能手册已更新，请重新提问")
            self.loaded.append(
                dict(
                    key=key,
                    title=guide["title"],
                    version=guide["version"],
                    steps=guide["steps"],
                )
            )
            if key == "mainImage" and (not self.context or not self.context["sku"]):
                if not self.context and not self.choices and "products" in keys and not codes(text):
                    from .product_catalog import PRODUCTS

                    self.choices = [
                        dict(label=p["name"] + " · " + p["spec"], text=p["sku"] + " 准备主图")
                        for p in PRODUCTS[:8]
                    ]
                if not self.choices and not (
                    self.context and self.context.get("pendingImage")
                ):
                    self.answers.append("请先核对具体商品规格，尚未提交图片任务。")
                continue
            if key == "products":
                answer = self.product(text, context)
                if self.context and "mainImage" in keys and not self.context["sku"]:
                    self.context.update(
                        pendingImage=True,
                        imageVersion=self.guides["mainImage"]["version"],
                    )
                    self.answers.append(
                        answer
                        + "\n请回复第几个规格，例如「第二个」。确认规格后再检查图片流程，未提交任务。"
                    )
                    continue
                if not self.context or answer.startswith("仅匹配"):
                    self.answers.append(answer)
                    continue
            else:
                title = cap.name
                if key == "finance":
                    title = (
                        "计算逾期天数和账龄区间"
                        if re.search("账龄|逾期", text)
                        else "核算收款差额"
                    )
                answer = self.skill(key, text, title)
            if not workflow:
                self.answers.append(answer)
            if combined:
                from .agents import finance_answer

                self.answers.append(
                    self.execute(
                        "balance",
                        key,
                        "核算收款差额",
                        lambda: finance_answer(re.sub("账龄|逾期|到期", "", text)),
                    )
                )
            if workflow:
                self.answers.append(
                    self.execute(
                        "workflow",
                        key,
                        "核对工作流可用性",
                        lambda: self.workflow(cap, text),
                    )
                )
        # A digression need not lose a product selection. Carry identifiers only,
        # never business text, tool results or pending actions across topics.
        if (
            context and not self.context and not excluded and not self.preview
            and "products" in tools and "products" not in keys
            and context.owner == self.uid and context.age + 1 < rounds
            and context.version == self.rules["version"]
            and context.enterpriseVersion == self.company["version"]
            and context.guideVersion == self.guides["products"]["version"]
        ):
            self.context = context.model_dump()
            self.context.update(age=context.age + 1, pendingImage=False, imageVersion=None)
        if not self.answers:
            self.answers.append(no_intent(self.team, tools.values()))
        return dict(
            answer="\n\n".join(self.answers),
            steps=self.steps,
            tool=self.shortcut,
            context=self.context,
        )


class PreviewTurn(Turn):
    """Admin-only simulation with an unpublished configuration, no employee identity."""

    preview = True

    def check(self):
        if time.monotonic() >= self.deadline:
            raise HTTPException(504, "演练超时，请缩小范围")
        return self.rules
