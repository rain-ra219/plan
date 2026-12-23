from datetime import datetime, timedelta
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..agents import PRODUCTS, local_request, run_local, tools_for
from .. import enterprise
from ..catalog import (
    TEAMS,
    ITEMS,
    REGISTRY,
    load,
    save,
    policy,
    catalog,
    permitted,
    JOB_KEYS,
)
from ..database import get_conn, now_iso, BEIJING_TZ
from .users import require_admin
from tools.model_provider.breaker import inspect, identity
from tools.model_provider.service import chat_completion_endpoint
from tools.knowledge_base.model_clients import model_endpoint

router = APIRouter()
admin = APIRouter(prefix="/api/admin/agents", dependencies=[Depends(require_admin)])
Team = Literal["commerce", "finance", "hr"]


class Overrides(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    routing: str = Field(default="", max_length=600)
    knowledge: str = Field(default="", max_length=600)
    answer: str = Field(default="", max_length=600)


class Company(Overrides):
    name: str = Field(min_length=1, max_length=30)
    identity: str = Field(min_length=1, max_length=1200)
    routing: str = Field(min_length=1, max_length=600)
    knowledge: str = Field(min_length=1, max_length=600)
    answer: str = Field(min_length=1, max_length=600)
    version: int = Field(ge=1)


class Config(BaseModel):
    overrides: Overrides = Field(default_factory=Overrides)
    name: str = Field(min_length=1, max_length=30)
    persona: str = Field(min_length=1, max_length=1600)
    manual: list[str]
    agent: list[str]
    bases: list[str] | None = None
    mcp: list[tuple[str, str]] | None = None
    daily: int = Field(default=0, ge=0, le=1000000)
    concurrent: int = Field(default=0, ge=0, le=1000)
    planning: bool = True
    cloud: bool = False
    cloudBases: list[str] = Field(default_factory=list)
    version: int = Field(ge=1)


class ProductContext(BaseModel):
    enterpriseVersion: int = Field(default=1, ge=1)
    owner: str = Field(max_length=128)
    version: int
    code: str = Field(pattern=r"^[0-9]{3}$")
    sku: str = Field(default="", max_length=32)


class ReadQuery(BaseModel):
    server: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    arguments: dict
    confirmed: Literal[True]


class Question(BaseModel):
    context: ProductContext | None = None
    mcp: ReadQuery | None = None
    planning: bool = False
    content: str = Field(min_length=1, max_length=1500)


class Preview(Question):
    config: Config


class Backup(BaseModel):
    primary: str
    target: str = ""


def check_config(conn, team, payload):
    rules = payload.model_dump(mode="json")
    if not payload.name.strip() or not payload.persona.strip():
        raise HTTPException(400, "名称和岗位指令不能为空")
    eligible = {t.key for t in ITEMS if t.team == team}
    if not set(payload.agent) <= set(payload.manual) <= eligible:
        raise HTTPException(400, "助手只能使用本部门已开放工具")
    ids = {r[0] for r in conn.execute("SELECT id FROM knowledge_bases")}
    if not set(payload.bases or []) <= ids:
        raise HTTPException(400, "知识库已变更")
    if not set(payload.cloudBases) <= (
        ids if payload.bases is None else set(payload.bases)
    ):
        raise HTTPException(400, "云端资料超出部门授权")
    if payload.cloud and not payload.cloudBases:
        raise HTTPException(400, "请选择已审查的公开或虚拟知识库")
    mappings = {
        (r["server_id"], r["tool_name"])
        for r in conn.execute(
            "SELECT server_id,tool_name FROM mcp_tool_mappings WHERE read_only=1"
        )
    }
    if not set(payload.mcp or []) <= mappings or (team != "commerce" and payload.mcp):
        raise HTTPException(400, "MCP 映射不在授权范围")
    return rules


def model_rows(conn):
    return conn.execute("""SELECT id,name,purpose,model,base_url,provider_mode FROM model_profiles
        WHERE enabled=1 AND model!='' ORDER BY name""").fetchall()


def model_status(row):
    op = {"embedding": "embeddings", "rerank": "rerank"}.get(row["purpose"])
    url = (
        model_endpoint(row["base_url"], op)
        if op
        else chat_completion_endpoint(row["base_url"])
    )
    return dict(
        id=row["id"],
        name=row["name"],
        purpose=row["purpose"],
        model=row["model"],
        eligible=not op
        and row["provider_mode"] == "chat"
        and row["purpose"] in ("default", "text", "demo"),
        **inspect(identity(url, row["model"])),
    )


def audit(conn, request, operation, detail):
    events = load(conn, "audit", [])
    save(
        conn,
        "audit",
        [
            dict(
                at=now_iso(),
                actor=request.state.user_id,
                operation=operation,
                detail=detail,
            ),
            *events,
        ][:200],
    )


@admin.get("")
def overview():
    with get_conn() as conn:
        teams = {}
        for key in TEAMS:
            teams[key] = dict(
                active=policy(conn, key),
                draft=load(conn, "draft." + key, None),
                versions=load(conn, "history." + key, []),
            )
        mcp = [
            dict(
                server=r["server_id"],
                name=r["tool_name"],
                enabled=bool(
                    r["mapping_enabled"]
                    and r["chat_enabled"]
                    and r["server_enabled"]
                    and r["status"] == "healthy"
                ),
            )
            for r in conn.execute("""SELECT m.server_id,m.tool_name,m.enabled AS mapping_enabled,m.chat_enabled,s.enabled AS server_enabled,s.status
             FROM mcp_tool_mappings m JOIN mcp_servers s ON s.id=m.server_id WHERE m.read_only=1""")
        ]
        return dict(
            enterprise=dict(
                active=enterprise.published(conn),
                draft=load(conn, "enterprise.draft", None),
                versions=load(conn, "enterprise.history", []),
                defaults=enterprise.BASE,
            ),
            teams=teams,
            items=[t.public() for t in ITEMS],
            mcp=mcp,
            bases=[
                dict(r)
                for r in conn.execute(
                    "SELECT id,name FROM knowledge_bases ORDER BY name"
                )
            ],
            models=[model_status(r) for r in model_rows(conn)],
            fallback=load(conn, "fallback", {}),
            audit=load(conn, "audit", [])[:10],
        )


@admin.put("/fallback")
def fallback(payload: Backup, request: Request):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        models = {
            m["id"]: m for m in map(model_status, model_rows(conn)) if m["eligible"]
        }
        routes = load(conn, "fallback", {})
        from ..auth import require_config_access

        require_config_access(request)
        if payload.target:
            if (
                payload.primary not in models
                or payload.target not in models
                or payload.primary == payload.target
            ):
                raise HTTPException(400, "仅能选择不同的可用对话配置")
            routes[payload.primary] = payload.target
        else:
            routes.pop(payload.primary, None)
        save(conn, "fallback", routes)
        audit(conn, request, "更改对话备选", payload.primary)
        return routes


@admin.put("/enterprise/{action}")
def save_enterprise(
    action: Literal["draft", "publish"], payload: Company, request: Request
):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = enterprise.published(conn)
        if current["version"] != payload.version:
            raise HTTPException(409, "其他窗口已发布新版本，请刷新后重新核对")
        data = payload.model_dump()
        if action == "publish":
            data["version"] += 1
            save(
                conn,
                "enterprise.history",
                [current, *load(conn, "enterprise.history", [])][:10],
            )
            save(conn, "enterprise.active", data)
            save(conn, "enterprise.draft", None)
        else:
            save(conn, "enterprise.draft", data)
        audit(
            conn,
            request,
            "发布企业助手" if action == "publish" else "保存企业草稿",
            f"企业助手 V{data['version']}",
        )
        return data


class Composition(BaseModel):
    company: Company | None = None
    department: Config | None = None


@admin.post("/{team}/effective")
def effective(team: Team, payload: Composition):
    with get_conn() as conn:
        company = (
            payload.company.model_dump()
            if payload.company
            else enterprise.published(conn)
        )
        rules = (
            check_config(conn, team, payload.department)
            if payload.department
            else policy(conn, team)
        )
        return dict(
            **enterprise.preview(company, rules, tools_for(conn, team, rules)),
            planningEnabled=rules.get("planning", False),
            cloudEnabled=rules.get("cloud", False),
            bases=rules.get("bases"),
            cloudBases=rules.get("cloudBases", []),
            simulation=bool(payload.company or payload.department),
        )


@admin.post("/{team}/preview")
def preview(team: Team, payload: Preview):
    with get_conn() as conn:
        rules = check_config(conn, team, payload.config)
        return dict(
            name=rules["name"],
            persona=rules["persona"],
            **run_local(conn, team, rules, payload.content, True),
        )


@admin.put("/{team}/{action}")
def apply_config(
    team: Team, action: Literal["draft", "publish"], payload: Config, request: Request
):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rules = check_config(conn, team, payload)
        old = policy(conn, team)
        if old["version"] != payload.version:
            raise HTTPException(409, "配置已更新，请刷新后重试")
        if action == "publish":
            from ..agents import document_versions

            rules["approved"] = (
                document_versions(conn, rules["cloudBases"]) if rules["cloud"] else {}
            )
            rules["version"] += 1
            save(
                conn, "history." + team, [old, *load(conn, "history." + team, [])][:10]
            )
            save(conn, "published." + team, rules)
            save(conn, "draft." + team, None)
        else:
            save(conn, "draft." + team, rules)
        audit(
            conn,
            request,
            "发布" if action == "publish" else "保存草稿",
            f"{team} v{rules['version']}",
        )
        return rules


@router.get("/api/auth/capabilities")
def capabilities(request: Request):
    with get_conn() as conn:
        user = conn.execute(
            "SELECT department,role FROM users WHERE id=?", (request.state.user_id,)
        ).fetchone()
        return catalog(conn, user) if user else {}


@router.get("/api/products")
def products(request: Request):
    return dict(virtual=True, items=PRODUCTS)


@router.post("/api/chat/agent")
def ask(payload: Question, request: Request):
    with get_conn() as conn:
        return local_request(
            conn,
            request,
            payload.content,
            payload.planning,
            payload.context,
            payload.mcp,
        )


@router.get("/api/auth/my-runs")
def my_runs(request: Request):
    with get_conn() as conn:
        uid = request.state.user_id
        team = getattr(request.state, "department", "")
        keys = REGISTRY if request.state.user_role == "admin" else permitted(conn, team)
        rows = conn.execute(
            """SELECT q.id,q.workflow_id,q.status,q.created_at,q.ended_at,q.attempt_count
          FROM task_queue q JOIN app_settings a ON a.key='plan.v11.owner.' || q.id
          WHERE a.value=? ORDER BY q.created_at DESC LIMIT 100""",
            (json.dumps([uid, team], ensure_ascii=False),),
        )
        return [
            dict(**dict(r), name=keys[JOB_KEYS[r["workflow_id"]]].name)
            for r in rows
            if JOB_KEYS.get(r["workflow_id"]) in keys
        ]


@admin.get("/metrics")
def metrics():
    start = (datetime.now(BEIJING_TZ).date() - timedelta(days=6)).isoformat()
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT substr(created_at,1,10) AS day, summary_json
            FROM chat_traces WHERE created_at>=? ORDER BY created_at""",
            (start,),
        )
        days = {}
        for row in rows:
            item = days.setdefault(
                row["day"], dict(requests=0, failed=0, tokens=0, missing=0)
            )
            trace = json.loads(row["summary_json"])
            item["requests"] += 1
            item["failed"] += int(trace.get("status") == "failed")
            for call in trace.get("model_calls", []):
                tokens = call.get("usage", {}).get("total_tokens")
                if tokens is None:
                    item["missing"] += 1
                else:
                    item["tokens"] += int(tokens)
        return days


router.include_router(admin)
