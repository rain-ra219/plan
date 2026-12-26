"""Local playbooks, one per registered capability. No executable instructions."""

from typing import Annotated
from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints, field_validator
from .catalog import REGISTRY, load, save

# Operations and permission checks remain in code. Text is for employees only.
STARTERS = {
    "products": (
        "查询商品规格",
        "查询产品 001",
        ["查款", "选规格"],
        [
            "核对三位商品编号，保留前导零。",
            "按 SKU 确认容量与包装，再核对用途和注意事项。",
            "虚拟资料无法证明真实库存、售价或发货时间。",
        ],
    ),
    "commerce": (
        "店铺经营核查",
        "有多少店铺和竞品？",
        ["门店数量", "竞对监测"],
        [
            "确认统计范围和启用的店铺。",
            "查看最近同步时间，区分配置数量与实时经营数据。",
            "确认平台和商品后，再手动执行同步或采集。",
        ],
    ),
    "acquisition": (
        "线索跟进",
        "怎样跟进获客线索？",
        ["潜客跟进"],
        [
            "按来源和意向整理线索，先排除重复项。",
            "复核联系人、授权和内容后再决定是否外发。",
        ],
    ),
    "personalShop": (
        "试款订单核查",
        "试款订单有多少？",
        ["待处理试单"],
        [
            "查看待处理订单，核对款号与下单日期。",
            "在试款工作台核实订单状态，避免重复处理。",
        ],
    ),
    "migration": (
        "商品搬家检查",
        "一键搬家前要准备什么？",
        ["迁移商品"],
        [
            "确认来源商品和目标店铺，在本机检查登录状态。",
            "核对规格、价格、图片授权和缺失属性。",
            "由员工在工具中确认后提交。",
        ],
    ),
    "tradeInbox": (
        "询盘处理",
        "国际站询盘如何回复？",
        ["回复买家"],
        [
            "核对客户最近的问题、数量与目的地。",
            "确认报价有效期、交期和物流依据。",
            "检查会话与收件人后由员工发送。",
        ],
    ),
    "support": (
        "客服接待",
        "有多少待处理客服会话？",
        ["排队会话"],
        [
            "确认等待人工接待的会话数。",
            "先查看上下文，再接手会话，模拟记录不作为真实订单依据。",
        ],
    ),
    "xhsReport": (
        "内容周报",
        "小红书周报怎么做？",
        ["笔记分析"],
        [
            "确定周报时间范围、关键词和样本。",
            "复查分析口径与授权范围，再手动启动周报。",
        ],
    ),
    "mainImage": (
        "商品图片制作",
        "产品 001 第二个规格准备主图",
        ["配图", "做详情图"],
        [
            "先确定商品编号、SKU 和包装形态。",
            "对照产品资料核实卖点，避免虚构功效。",
            "核对图片授权、比例、数量和费用后手动提交。",
        ],
    ),
    "upload": (
        "线索导入",
        "如何清洗 CSV？",
        ["导入表格"],
        [
            "检查表头、编码和必填字段，先去重。",
            "确认导入目标和数据授权后，再提交到目标表。",
        ],
    ),
    "data": (
        "客户资料查阅",
        "打开客户列表",
        ["查看线索"],
        [
            "先按来源和日期缩小查阅范围。",
            "核对数据用途，不要将客户原文粘贴到模型对话中。",
        ],
    ),
    "finance": (
        "收款与账龄核对",
        "应收 128.80 实收 100",
        ["少收多少", "对金额"],
        [
            "统一币种和截止日，仅在对话中使用虚拟算例。",
            "核对收款差额、退款和手续费，账龄按到期日复算。",
            "真实账表仅在财务工具中本地处理。",
        ],
    ),
    "users": (
        "员工账号管理",
        "员工离职如何处理？",
        ["人员异动", "离岗"],
        [
            "确认员工身份、部门和已批准的操作。",
            "调岗后复核资料授权，离职时优先停用普通账号。",
            "管理员账号由负责人维护，助手不会直接修改账号。",
        ],
    ),
}

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]
Trigger = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=24)
]


class Guide(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    version: int = Field(ge=1)
    enabled: bool
    title: str = Field(min_length=1, max_length=40)
    example: Text
    triggers: list[Trigger] = Field(max_length=8)
    steps: list[Text] = Field(min_length=1, max_length=8)

    @field_validator("triggers", "steps")
    @classmethod
    def unique(cls, items):
        if len(set(x.casefold() for x in items)) != len(items):
            raise ValueError("请删除重复项")
        return items


def default(key):
    cap = REGISTRY[key]
    title, example, triggers, steps = STARTERS.get(
        key, (cap.name, cap.name, [], [cap.skill])
    )
    return Guide(
        title=title,
        example=example,
        triggers=triggers,
        steps=steps,
        version=1,
        enabled=True,
    ).model_dump()


def index(conn, team):
    # Read only routing metadata on hot paths. The guide body is loaded on a match.
    stored = load(conn, "guides.index." + team, {})
    result = {}
    for key, cap in REGISTRY.items():
        if cap.team != team:
            continue
        data = stored.get(key)
        if data is None:
            title, _, triggers, _ = STARTERS.get(key, (cap.name, cap.name, [], []))
            data = dict(version=1, enabled=True, title=title, triggers=triggers)
        result[key] = {k: data[k] for k in ("version", "enabled", "title", "triggers")}
    return result


def active(conn, key):
    return load(conn, "guide.active." + key, default(key))


def details(conn, key):
    return dict(
        active=active(conn, key),
        draft=load(conn, "guide.draft." + key, None),
        history=load(conn, "guide.history." + key, []),
        defaults=default(key),
    )


def update(conn, key, payload, publish):
    old = active(conn, key)
    if old["version"] != payload.version:
        raise HTTPException(409, "技能手册已更新，请重新载入后再编辑")
    data = payload.model_dump()
    if not publish:
        save(conn, "guide.draft." + key, data)
        return
    data["version"] += 1
    save(
        conn,
        "guide.history." + key,
        [old, *load(conn, "guide.history." + key, [])][:10],
    )
    save(conn, "guide.active." + key, data)
    save(conn, "guide.draft." + key, None)
    team = REGISTRY[key].team
    stored = load(conn, "guides.index." + team, {})
    stored[key] = {k: data[k] for k in ("version", "enabled", "title", "triggers")}
    save(conn, "guides.index." + team, stored)


def matches(cap, meta, text):
    return any(
        word.casefold() in text.casefold()
        for word in (cap.name, *cap.triggers, meta["title"], *meta["triggers"])
    )
