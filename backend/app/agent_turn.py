"""Bounded department turn. Only public catalog identifiers can cross turns."""

import json
import re
import time

from fastapi import HTTPException

from .agents import guard, matching_products, run_local, tools_for
from .catalog import policy
from .enterprise import published
from . import skill_guides
from .workflow_registry import WorkflowRegistryError, ensure_workflow_available

MAX_STEPS = 5
TURN_SECONDS = 20
ORDINAL = re.compile(r"第([一二三四五六七八九1-9])(?:个|款|种|项|条|件)?")
CODE = re.compile(r"(?<!\d)\d{3}(?:-[a-z0-9]+)?(?!\d)", re.I)


def explain_intent(text, tools, guides, selected=None, context=None):
    """Shared by live local turns and the administrator's offline exercise."""
    text = text.strip().lower()
    matches = {
        k: list(
            dict.fromkeys(
                word
                for word in (
                    cap.name,
                    *cap.triggers,
                    guides[k]["title"],
                    *guides[k]["triggers"],
                )
                if word and word.casefold() in text.casefold()
            )
        )
        for k, cap in tools.items()
    }
    keys = [k for k, cap in tools.items() if matches[k]]
    if selected:
        keys = list(dict.fromkeys([k for k in selected if k in tools] + keys))
    follow = context and re.search(
        "第.|这个|这款|它|上一款|用法|怎么用|能发|注意事项|补充装", text
    )
    resume = (
        context
        and context.pendingImage
        and ORDINAL.search(text)
        and "mainImage" in tools
        and "products" in tools
        and context.imageVersion == guides["mainImage"]["version"]
    )
    if resume and "mainImage" not in keys:
        keys.append("mainImage")
    if "products" in tools and (
        "products" in keys or CODE.search(text) or follow or "mainImage" in keys
    ):
        keys = ["products"] + [k for k in keys if k != "products"]
        if "commerce" in keys and not re.search("店铺|竞品|经营|同步|电商运营", text):
            keys.remove("commerce")
    result = []
    for k in keys:
        reasons = list(matches[k])
        if selected and k in selected:
            reasons.append("模型选择")
        if k == "products":
            if CODE.search(text):
                reasons.append("款号 " + CODE.search(text)[0])
            if follow:
                reasons.append("沿用本轮商品上下文")
            if "mainImage" in keys:
                reasons.append("主图需要先确认规格")
        if k == "mainImage" and resume:
            reasons.append("继续上次主图请求")
        result.append(dict(key=k, name=tools[k].name, reasons=reasons))
    return result


class Turn:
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

    def check(self):
        if self.guides != skill_guides.index(self.conn, self.team):
            raise PermissionError("技能手册已更新，请重新提问")
        if time.monotonic() >= self.deadline:
            raise HTTPException(504, "本次处理超时，已停止后续步骤。请缩小查询范围。")
        guard(
            self.conn,
            self.uid,
            self.team,
            self.rules["version"],
            enterprise_version=self.company["version"],
        )

    def allowed(self):
        self.check()
        return {
            c.key: c
            for c in tools_for(self.conn, self.team, policy(self.conn, self.team))
        }

    def execute(self, kind, key, label, action):
        """Common gate for catalog skills, dependent lookups, workflow checks and MCP."""
        if (kind, key) in self.seen or len(self.steps) >= MAX_STEPS:
            raise HTTPException(409, "已停止重复或超出上限的步骤，请拆分任务")
        self.seen.add((kind, key))
        self.check()
        if kind != "mcp" and key not in self.allowed():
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
        if not sources or sources[0].get("status") == "input_required":
            return "请补全所需参数后重新确认查询，本轮已停止。"
        body = sources[0]["text"]
        return body[:4000] + ("…（结果已截断）" if len(body) > 4000 else "")

    def product(self, text, context):
        ordinal = ORDINAL.search(text)
        query = text
        if context and not CODE.search(text) and not matching_products(text):
            if (
                context.owner != self.uid
                or context.guideVersion != self.guides["products"]["version"]
                or context.version != self.rules["version"]
                or context.enterpriseVersion != self.company["version"]
            ):
                raise PermissionError("账号或授权已变化，请重新指定产品编号")
            query = context.code if ordinal else context.sku or context.code
        rows = self.execute(
            "lookup", "products", "查找虚拟产品", lambda: matching_products(query)
        )
        if not rows:
            return "未匹配虚拟产品，请提供三位编号，如 001。"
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
        if len(rows) == 1:
            self.context["sku"] = rows[0]["sku"]
        # Only identifiers from the previous result may become lookup arguments.
        target = self.context["sku"] or self.context["code"]
        answer = self.skill("products", target, "读取规格与使用注意事项")
        if re.search("库存|现货|发货|能发|够不够|能卖|报价|售价", text):
            answer += "\n虚拟资料没有真实库存和售价，无法确认供货数量或承诺发货。"
        return answer

    def skill(self, key, text, title):
        result = self.execute(
            "skill",
            key,
            title,
            lambda: run_local(self.conn, self.team, self.rules, text, selected=key),
        )
        self.shortcut = result["tool"]
        return result["answer"]

    def workflow(self, cap, text):
        workflow = next((w for w in cap.workflows if w in text), cap.workflows[0])
        if "详情" in text and "product-main-detail" in cap.workflows:
            workflow = "product-main-detail"
        if "价格" in text and "commerce-price-capture" in cap.workflows:
            workflow = "commerce-price-capture"
        try:
            definition = ensure_workflow_available(self.conn, workflow)
        except WorkflowRegistryError:
            return "该流程暂不可用，未提交任务。"
        return f"已核对流程 {definition.workflow_id}，需打开工具后手动确认，尚未执行。"

    def run(self, text, selected=None, context=None, mcp=None):
        tools = self.allowed()
        if mcp:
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
            return dict(answer=answer, steps=self.steps, tool=None, context=None)
        text = text.strip().lower()
        self.intent = explain_intent(text, tools, self.guides, selected, context)
        keys = [item["key"] for item in self.intent]
        for key in keys:
            cap = tools[key]
            workflow = cap.workflows and (
                cap.mode != "只读查询" or re.search("同步|采集|流程", text)
            )
            combined = (
                key == "finance" and re.search("账龄|逾期", text) and "实收" in text
            )
            cost = 1 + int(bool(workflow)) + int(key == "products" or bool(combined))
            if len(self.steps) + cost > MAX_STEPS:
                self.answers.append("已到本轮步骤上限，请将其余任务单独提问。")
                break
            if key not in self.allowed():
                raise PermissionError("工具已停用，请重新提问")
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
                self.answers.append("请先核对具体商品规格，尚未提交图片任务。")
                break
            if key == "products":
                answer = self.product(text, context)
                if (
                    self.context
                    and "mainImage" in keys
                    and not self.context["sku"]
                    and len(keys) <= 2
                ):
                    self.context.update(
                        pendingImage=True,
                        imageVersion=self.guides["mainImage"]["version"],
                    )
                    self.answers.append(
                        answer
                        + "\n请回复第几个规格，例如「第二个」。确认规格后再检查图片流程，未提交任务。"
                    )
                    break
                if not self.context or answer.startswith("仅匹配"):
                    self.answers.append(answer)
                    break
            else:
                answer = self.skill(key, text, cap.name)
            self.answers.append(answer)
            if combined:
                from .agents import finance_answer

                self.answers.append(
                    self.execute(
                        "balance",
                        key,
                        "核算收款差额",
                        lambda: finance_answer(re.sub("账龄|逾期", "", text)),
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
        if not self.answers:
            return dict(
                **run_local(self.conn, self.team, self.rules, text),
                steps=[],
                context=None,
            )
        return dict(
            answer="\n\n".join(self.answers),
            steps=self.steps,
            tool=self.shortcut,
            context=self.context,
        )
