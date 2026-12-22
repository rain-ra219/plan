"""Personal account summary. No caller-selected identity or external provider calls."""
from datetime import datetime, timedelta
import os
import time

from fastapi import APIRouter, HTTPException, Request

from ..chat_limits import shared_enabled
from ..database import BEIJING_TZ, from_json, get_conn, now_iso, to_json
from ..secrets import resolve_secret
from ..workflow_registry import ensure_workflow_available, WorkflowRegistryError
from .users import public_chat_settings_dict, user_knowledge_base_ids

router = APIRouter(prefix="/api/auth/account")
LABELS = {"commerce": "电商部", "finance": "财务部", "hr": "人事部", "": "未分配"}
TOOLS = {
    "commerce": {
        "acquisition": "内容获客", "personalShop": "个人店试款", "migration": "一键搬家",
        "tradeInbox": "AI 智能客服", "support": "模拟店铺接待", "commerce": "电商运营",
        "xhsReport": "小红书洞察", "mainImage": "商品图片生成", "upload": "CSV 线索处理", "data": "业务数据",
    },
    "finance": {"finance": "财务工具"},
    "hr": {"users": "用户管理"},
}
ADMIN = {"intake": "飞书自动化", "workflows": "工作流目录", "runs": "运行记录",
         "knowledge": "知识库", "chat": "知识库问答", "modules": "功能模块",
         "mcp": "MCP 管理", "configs": "配置中心"}
WORKFLOWS = {"xhsReport": "xhs-weekly-report", "mainImage": "product-main-image", "upload": "lead-import-to-feishu"}


def catalog(user):
    if user["role"] == "admin":
        return {**TOOLS["commerce"], **TOOLS["finance"], **TOOLS["hr"], **ADMIN}
    return TOOLS.get(user["department"], {})


def current(conn, request, *, lock=False):
    suffix = " FOR UPDATE" if lock and getattr(conn, "postgres", False) else ""
    row = conn.execute("""SELECT id, username, role, department, last_login_at, created_at, tool_usage_json
        FROM users WHERE id=? AND enabled=1""" + suffix, (request.state.user_id,)).fetchone()
    if not row or row["role"] != request.state.user_role or row["department"] != getattr(request.state, "department", ""):
        raise HTTPException(401, "账号状态已变更，请重新登录")
    return row


def quota(conn, uid):
    if shared_enabled():
        from ..shared_admission import database
        import psycopg
        try:
            with database() as pg:
                return pg.execute("""SELECT count(*) FROM chat_usage WHERE user_id=%s
                    AND created_at > now() - interval '24 hours'""", (uid,)).fetchone()[0]
        except psycopg.Error:
            return None
    return conn.execute("SELECT count(*) FROM chat_request_usage WHERE user_id=? AND created_at>?",
                        (uid, time.time() - 86400)).fetchone()[0]


def configured(key):
    try:
        return bool(resolve_secret(key))
    except ValueError:
        return False


def status(conn, key, user, bases):
    if key in WORKFLOWS:
        try:
            ensure_workflow_available(conn, WORKFLOWS[key])
        except WorkflowRegistryError:
            return "停用", "工作流未启用或未注册"
    if key == "migration":
        if os.getenv("PLAN_MIGRATION_MODE") == "local_only":
            return "仅本机", "请在已登录店铺的 Windows 电脑操作"
        return "需本机服务", "需启动搬家助手并登录店铺"
    if key == "tradeInbox":
        from tools.customer_service.alibaba_im import binding_for
        try:
            binding_for(user["id"])
        except HTTPException as exc:
            return "部分可用", "暂未绑定卖家，可查看示例会话" if exc.status_code == 409 else "国际站配置不完整，可查看示例会话"
        return "已配置", "已绑定国际站账号"
    if key == "mainImage":
        from tools.product_main_image.workflow import get_capability_config
        config = get_capability_config(conn, "image.generate", "image-generator")
        if not configured(config.get("apiKey") or config.get("api_key")):
            return "部分可用", "未配置生成服务，仅能生成占位图"
        return "已配置", "图片生成服务已配置"
    if key == "finance":
        return "可用", "收款对账、应收账龄 · 浏览器本地计算"
    if key == "users":
        return "可用", "员工管理和知识库授权" if user["role"] == "admin" else "仅管理普通员工账号"
    if key == "assistant":
        if not bases:
            return "待授权", "尚无可访问的知识库"
        settings = public_chat_settings_dict(conn)
        model = settings["modelProfileId"] or next((m["id"] for m in settings["models"]), "")
        row = conn.execute("SELECT api_key FROM model_profiles WHERE id=? AND enabled=1 AND model!=''", (model,)).fetchone()
        if not row or not configured(row["api_key"]):
            return "待配置", "回答模型未配置"
        return "已配置", f"可访问 {bases} 个知识库"
    if key == "commerce":
        if not conn.execute("SELECT 1 FROM commerce_shops WHERE enabled=1 LIMIT 1").fetchone():
            return "部分可用", "可做经营分析与竞品管理，库存未接入"
    if key in ("xhsReport", "upload", "intake"):
        return "已开放", "接入外部服务后可执行，未进行联网检测"
    return "可用", "当前账号已获授权"


@router.post("/open/{tool}")
def opened(tool: str, request: Request):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = current(conn, request, lock=True)
        if tool not in catalog(user):
            raise HTTPException(403, "该工具未授权")
        usage = from_json(user["tool_usage_json"], {})
        usage[tool] = {"count": usage.get(tool, {}).get("count", 0) + 1, "last": now_iso()}
        conn.execute("UPDATE users SET tool_usage_json=? WHERE id=?", (to_json(usage), user["id"]))
    return {"ok": True}


@router.get("")
def summary(request: Request):
    with get_conn() as conn:
        user = current(conn, request)
        uid = user["id"]
        admin = user["role"] == "admin"
        end = datetime.now(BEIJING_TZ).date()
        start = end - timedelta(days=6)
        counts = {str(start + timedelta(days=i)): 0 for i in range(7)}
        for row in conn.execute("""SELECT substr(created_at,1,10) AS day, count(*) AS n FROM chat_messages
            WHERE user_id=? AND role='user' AND created_at>=? AND created_at<?
            GROUP BY substr(created_at,1,10)""", (uid, str(start), str(end + timedelta(days=1)))):
            if row["day"] in counts:
                counts[row["day"]] = row["n"]
        sessions = conn.execute("SELECT count(*) FROM chat_sessions WHERE user_id=?", (uid,)).fetchone()[0]
        bases = (conn.execute("SELECT count(*) FROM knowledge_bases").fetchone()[0] if admin
                 else len(user_knowledge_base_ids(conn, uid)))
        usage = from_json(user["tool_usage_json"], {})
        tools = []
        for key, label in {"assistant": "用户端问答", **catalog(user)}.items():
            state, detail = status(conn, key, user, bases)
            tools.append(dict(key=key, name=label, state=state, detail=detail,
                              opens=usage.get(key, {}).get("count", 0), last=usage.get(key, {}).get("last")))
        return dict(username=user["username"], role="管理员" if admin else "员工",
                    department="平台管理" if admin else LABELS[user["department"]],
                    created=user["created_at"], lastLogin=user["last_login_at"],
                    requests=quota(conn, uid), sessions=sessions, days=counts, tools=tools,
                    checkedAt=now_iso())
