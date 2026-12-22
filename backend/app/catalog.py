"""Department grants and capability metadata. UI, agent and HTTP checks share these keys."""

from dataclasses import dataclass, asdict
from contextvars import ContextVar
import json

from .database import now_iso
from .workflow_registry import ensure_workflow_available, WorkflowRegistryError

actor = ContextVar("request_actor", default=None)
TEAMS = {
    "commerce": (
        "电商运营助手",
        "从商品规格、库存、经营数据和售后流程出发。说明数据口径，区分事实与建议，不虚构功效和销量。",
    ),
    "finance": (
        "财务核对助手",
        "核对收款差额、账龄和截止日。先列计算依据与金额单位，再提示异常。仅使用虚拟算例，实际账表在浏览器处理。",
    ),
    "hr": (
        "人事服务助手",
        "说明入职、岗位调整、停用和账号管理步骤。只提供操作指引，不能披露员工隐私、修改账号或管理管理员。",
    ),
}
ADMIN = {
    "intake": "飞书自动化",
    "workflows": "工作流目录",
    "runs": "运行记录",
    "knowledge": "知识库",
    "chat": "知识库问答",
    "modules": "功能模块",
    "mcp": "MCP 管理",
    "configs": "配置中心",
    "agents": "智能体与授权",
}


@dataclass(frozen=True)
class Capability:
    key: str
    name: str
    team: str
    paths: tuple
    skill: str
    mode: str = "员工操作"
    scope: str = "部门内部"
    workflows: tuple = ()
    triggers: tuple = ()

    def public(self):
        data = asdict(self)
        data.pop("paths")
        data.pop("triggers")
        return data


C = Capability
ITEMS = [
    C(
        "products",
        "产品中心",
        "commerce",
        ("products",),
        "按编号或名称查询虚拟产品、规格和注意事项",
        "只读查询",
        "虚拟公开",
        triggers=("产品", "商品资料", "规格", "洗手液", "洗洁精", "洗衣液"),
    ),
    C(
        "commerce",
        "电商运营",
        "commerce",
        ("commerce",),
        "查询已连接店铺与竞品数量，查看经营分析、库存和价格",
        "只读查询",
        workflows=("commerce-inventory-sync", "commerce-price-capture"),
        triggers=("店铺", "库存", "竞品", "经营", "电商运营"),
    ),
    C(
        "acquisition",
        "内容获客",
        "commerce",
        ("acquisition",),
        "查看内容获客与跟进流程，发送或登记前需人工审核",
        triggers=("获客", "跟进"),
    ),
    C(
        "personalShop",
        "个人店试款",
        "commerce",
        ("personal-shop",),
        "查询试款订单和待处理数量",
        "只读查询",
        triggers=("试款", "试销", "订单统计"),
    ),
    C(
        "migration",
        "一键搬家",
        "commerce",
        ("migration",),
        "在已登录店铺的 Windows 本机操作商品搬家",
        triggers=("搬家",),
    ),
    C(
        "tradeInbox",
        "AI 智能客服",
        "commerce",
        ("chat/trade-inbox",),
        "进入已绑定的国际站会话，核对客户消息后人工发送",
        scope="客户资料",
        triggers=("智能客服", "国际站", "询盘"),
    ),
    C(
        "support",
        "模拟店铺接待",
        "commerce",
        ("support",),
        "查询等待人工接待的模拟会话数量",
        "只读查询",
        "模拟数据",
        triggers=("接待", "待处理客服", "转人工"),
    ),
    C(
        "xhsReport",
        "小红书洞察",
        "commerce",
        ("xhs", "xhs-weekly-report"),
        "填写关键词和报告范围后由员工启动周报",
        workflows=("xhs-weekly-report",),
        triggers=("小红书", "周报"),
    ),
    C(
        "mainImage",
        "商品图片生成",
        "commerce",
        ("product-tasks", "generated-assets"),
        "准备商品信息、参考图和比例，确认后再启动生成",
        workflows=("product-main-image", "product-main-detail"),
        triggers=("生图", "主图", "商品图片"),
    ),
    C(
        "upload",
        "CSV 线索处理",
        "commerce",
        ("workflows/lead-import",),
        "校验 CSV 并人工确认导入目标",
        scope="客户资料",
        workflows=("lead-import-to-feishu",),
        triggers=("导入线索", "清洗", "csv"),
    ),
    C(
        "data",
        "业务数据",
        "commerce",
        ("leads", "customers"),
        "打开客户与线索列表，不自动外发客户原文",
        scope="客户资料",
        triggers=("客户列表", "业务数据"),
    ),
    C(
        "finance",
        "财务工具",
        "finance",
        ("finance",),
        "收款对账与应收账龄。仅本地进行差额或逾期天数计算",
        "本地计算",
        "敏感 · 禁止外发",
        triggers=("收款", "对账", "差额", "账龄", "逾期", "应收", "实收"),
    ),
    C(
        "users",
        "用户管理",
        "hr",
        ("admin/users",),
        "新建、调岗、重置和停用普通员工，管理员不可管理",
        "人工确认",
        "敏感 · 禁止外发",
        triggers=("员工", "入职", "离职", "账号", "调岗", "密码", "停用"),
    ),
]
REGISTRY = {c.key: c for c in ITEMS}
WORKFLOWS = {
    k: c.workflows[0]
    for k, c in REGISTRY.items()
    if len(c.workflows) == 1 or k == "mainImage"
}
JOB_KEYS = {w: c.key for c in ITEMS for w in c.workflows}


def load(conn, key, default):
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key=?", ("plan.v11." + key,)
    ).fetchone()
    return json.loads(row[0]) if row else default


def save(conn, key, value):
    conn.execute(
        """INSERT INTO app_settings(key,value,updated_at) VALUES (?,?,?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at""",
        ("plan.v11." + key, json.dumps(value, ensure_ascii=False), now_iso()),
    )


def defaults(team):
    name, persona = TEAMS[team]
    keys = [c.key for c in ITEMS if c.team == team]
    return dict(
        name=name,
        persona=persona,
        manual=keys,
        agent=keys,
        bases=None,
        mcp=[] if team != "commerce" else None,
        cloud=False,
        planning=True,
        daily=0,
        concurrent=0,
        cloudBases=[],
        version=1,
    )


def policy(conn, team):
    return load(conn, "published." + team, defaults(team))


def permitted(conn, team, agent=False):
    if team not in TEAMS:
        return {}
    rules = policy(conn, team)
    return {
        k: c
        for k, c in REGISTRY.items()
        if c.team == team
        and k in rules["manual"]
        and (not agent or k in rules["agent"])
    }


def available(conn, cap):
    if cap.key in WORKFLOWS:
        try:
            ensure_workflow_available(conn, WORKFLOWS[cap.key])
        except WorkflowRegistryError:
            return False
    return True


def catalog(conn, user):
    if user["role"] == "admin":
        return {**{c.key: c.name for c in ITEMS}, **ADMIN}
    return {k: c.name for k, c in permitted(conn, user["department"]).items()}


def key_for_path(path):
    for cap in ITEMS:
        if any(
            path == "/api/" + p or path.startswith("/api/" + p + "/") for p in cap.paths
        ):
            return cap.key
    return None


def controlled(conn, team, path):
    key = key_for_path(path.rstrip("/"))
    return not key or key in permitted(conn, team)


def team_for(conn, uid):
    row = conn.execute(
        "SELECT role,department,enabled FROM users WHERE id=?", (uid,)
    ).fetchone()
    if not row or not row["enabled"]:
        raise PermissionError("账号不可用")
    return row["department"] if row["role"] == "user" else ""
