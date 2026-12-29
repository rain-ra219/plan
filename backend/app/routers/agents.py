from datetime import datetime, timedelta
import json
from typing import Literal

from fastapi import Query, APIRouter, Depends, HTTPException, Request, Response, Path
from pydantic import BaseModel, Field, field_validator
from .. import prompt_library, model_budget as ledger

from .. import chat_context, showcase
from ..agent_actions import Decision, decide
from ..agents import local_request, tools_for
from .. import enterprise
from .. import skill_guides
from ..catalog import (
    available,
    TEAMS,
    ITEMS,
    REGISTRY,
    load,
    save,
    policy,
    normalize_policy,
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
    prompts: dict[str, str] = Field(default_factory=dict)

    @field_validator("prompts")
    @classmethod
    def check_prompts(cls, values):
        return prompt_library.validate(values)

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
    age: int = Field(default=0, ge=0, lt=chat_context.MAX_ROUNDS)
    guideVersion: int = Field(default=1, ge=1)
    pendingImage: bool = False
    imageVersion: int | None = None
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
    imageRequestId: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    context: ProductContext | None = None
    mcp: ReadQuery | None = None
    planning: bool = False
    content: str = Field(min_length=1, max_length=1500)


class Preview(Question):
    config: Config
    trialKey: str = Field(default="", max_length=80)
    trialWord: str = Field(default="", max_length=24)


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
        **inspect(identity(url, row["model"], row["purpose"] if op else "text")),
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


class ContextSettings(BaseModel):
    model_config = {"extra": "forbid"}
    rounds: int = Field(strict=True, ge=1, le=chat_context.MAX_ROUNDS)


@admin.put("/context")
def update_context(payload: ContextSettings, request: Request):
    with get_conn() as conn:
        save(conn, chat_context.SETTING, payload.rounds)
        audit(conn, request, "调整对话记忆", f"最近 {payload.rounds} 轮")
        return {"contextRounds": payload.rounds, "audit": load(conn, "audit", [])[:10]}


@admin.get("")
def overview():
    with get_conn() as conn:
        teams = {}
        for key in TEAMS:
            teams[key] = dict(
                active=policy(conn, key),
                draft=normalize_policy(key, load(conn, "draft." + key, None)),
                versions=[normalize_policy(key, v) for v in load(conn, "history." + key, [])],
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
            contextRounds=chat_context.rounds_for(conn),
            enterprise=dict(
                active=enterprise.published(conn),
                draft=load(conn, "enterprise.draft", None),
                versions=load(conn, "enterprise.history", []),
                defaults=enterprise.BASE,
                library=prompt_library.catalog(),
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


def guide_cap(key):
    if key not in REGISTRY:
        raise HTTPException(404, "未注册该能力")
    return REGISTRY[key]


@admin.get("/guides/{key}")
def guide_details(key: str):
    cap = guide_cap(key)
    with get_conn() as conn:
        return skill_guides.details(conn, cap.key)


@admin.put("/guides/{key}/{action}")
def write_guide(
    key: str,
    action: Literal["draft", "publish"],
    payload: skill_guides.Guide,
    request: Request,
):
    cap = guide_cap(key)
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        skill_guides.update(conn, key, payload, action == "publish")
        result = skill_guides.details(conn, key)
        event = (
            "保存手册草稿"
            if action == "draft"
            else "发布技能手册"
            if payload.enabled
            else "停用助手技能"
        )
        audit(conn, request, event, f"{cap.name} V{result['active']['version']}")
        return result


class GuideTrial(BaseModel):
    guide: skill_guides.Guide
    question: str = Field(min_length=1, max_length=300)


@admin.post("/guides/{key}/trial")
def try_guide(key: str, payload: GuideTrial):
    cap = guide_cap(key)
    with get_conn() as conn:
        rules = policy(conn, cap.team)
        authorized = (
            key in rules["agent"] and key in rules["manual"] and available(conn, cap)
        )
        match = skill_guides.matches(cap, payload.guide.model_dump(), payload.question)
        return dict(
            authorized=authorized,
            matched=match,
            enabled=payload.guide.enabled,
            steps=payload.guide.steps
            if match and authorized and payload.guide.enabled
            else [],
        )


@admin.put("/enterprise/{action}")
def save_enterprise(
    action: Literal["draft", "publish"], payload: Company, request: Request
):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = enterprise.published(conn)
        if current["version"] != payload.version:
            raise HTTPException(409, "其他窗口已发布新版本，请刷新后重新核对")
        if "prompts" not in payload.model_fields_set and current.get("prompts"):
            raise HTTPException(409, "请刷新后再编辑，当前版本包含提示词配置")
        data = payload.model_dump(exclude_unset=True)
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
        from ..agent_turn import PreviewTurn, explain_intent

        rules = check_config(conn, team, payload.config)
        tools = {t.key: t for t in tools_for(conn, team, rules)}
        guides = skill_guides.index(conn, team)
        turn = PreviewTurn(conn, "", team, rules)
        result = turn.run(payload.content)
        intent = turn.intent
        trial = None
        if payload.trialKey or payload.trialWord:
            key, word = payload.trialKey, payload.trialWord.strip()
            if key not in tools or len(word) < 2:
                raise HTTPException(400, "请选择当前开放的技能并填写 2–24 字的触发词")
            guides[key] = dict(guides[key], triggers=[*guides[key]["triggers"], word])
            trial = explain_intent(payload.content, tools, guides)
        return dict(
            intent=intent,
            trial=trial,
            available=[dict(key=t.key, name=t.name) for t in tools.values()],
            name=rules["name"],
            persona=rules["persona"],
            **result,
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
def capabilities(request: Request, initial: bool = False):
    from .auth import current_user
    with get_conn() as conn:
        user = conn.execute(
            "SELECT department,role FROM users WHERE id=?", (request.state.user_id,)
        ).fetchone()
        access = catalog(conn, user) if user else {}
        return dict(user=current_user(request), access=access) if initial else access


@router.post("/api/chat/agent")
def ask(payload: Question, request: Request, response: Response):
    with get_conn() as conn:
        if payload.imageRequestId:
            from ..agent_actions import generate_product_image

            if payload.mcp or payload.planning:
                raise HTTPException(400, "请单独提交生图请求")
            result = generate_product_image(conn, request, payload.content, payload.imageRequestId)
            if "job_id" in result:
                response.status_code = 202
            return result
        return local_request(
            conn,
            request,
            payload.content,
            payload.planning,
            payload.context,
            payload.mcp,
        )


@router.post("/api/chat/actions/{token}")
def confirm_action(payload: Decision, request: Request, response: Response,
                   token: str = Path(pattern=r"^[a-f0-9]{32}$")):
    with get_conn() as conn:
        try:
            result = decide(conn, request.state.user_id, token, payload)
        except PermissionError as exc:
            raise HTTPException(409, str(exc)) from exc
        if "job_id" in result:
            response.status_code = 202
        return result


@router.get("/api/auth/my-runs")
def my_runs(
    request: Request,
    page: bool = False,
    limit: int = Query(100, ge=1, le=100),
    before: str = Query("", max_length=64),
    before_id: str = Query("", max_length=128),
    status: str = Query("", max_length=32),
    query: str = Query("", max_length=80),
):
    if bool(before) != bool(before_id):
        raise HTTPException(422, "分页参数不完整")
    with get_conn() as conn:
        uid = request.state.user_id
        team = getattr(request.state, "department", "")
        keys = REGISTRY if request.state.user_role == "admin" else permitted(conn, team)
        workflows = [
            w
            for w, k in JOB_KEYS.items()
            if k in keys and query.strip().casefold() in keys[k].name.casefold()
        ]
        if not workflows:
            return {"items": [], "next": None} if page else []
        filters = [
            "a.value=?",
            "q.workflow_id IN (" + ",".join("?" for _ in workflows) + ")",
        ]
        params = [json.dumps([uid, team], ensure_ascii=False), *workflows]
        if status:
            filters.append("q.status=?")
            params.append(status)
        if before:
            filters.append("(q.created_at<? OR (q.created_at=? AND q.id<?))")
            params.extend([before, before, before_id])
        rows = conn.execute(
            f"""
            SELECT q.id,q.workflow_id,q.status,q.created_at,q.ended_at,q.attempt_count
            FROM task_queue q JOIN app_settings a ON a.key='plan.v11.owner.' || q.id
            WHERE {" AND ".join(filters)}
            ORDER BY q.created_at DESC,q.id DESC LIMIT ?
        """,
            [*params, limit + 1],
        ).fetchall()
        items = [
            dict(**dict(r), name=keys[JOB_KEYS[r["workflow_id"]]].name)
            for r in rows[:limit]
        ]
        if not page:
            return items
        cursor = None
        if len(rows) > limit:
            cursor = {"before": items[-1]["created_at"], "before_id": items[-1]["id"]}
        return {"items": items, "next": cursor}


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


class LimitRequest(BaseModel):
    monthly: int = Field(ge=0, le=100000000)
    reserve: int = Field(ge=0, le=100000000)
    version: int


class SettleRequest(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    ticket: str = Field(pattern=r"^[0-9a-f]{32}$")
    actual: int = Field(ge=0, le=100000000)


@router.get("/api/admin/agents/budget", dependencies=[Depends(require_admin)])
def read_budget(month: str = Query("", pattern=r"^$|^\d{4}-(0[1-9]|1[0-2])$")):
    with get_conn() as conn:
        return ledger.overview(conn, month or ledger.period())


@router.put("/api/admin/agents/budget", dependencies=[Depends(require_admin)])
def update_budget(payload: LimitRequest):
    if payload.reserve > payload.monthly or bool(payload.monthly) != bool(
        payload.reserve
    ):
        raise HTTPException(422, "启用时每次预留须大于零且不超过月预算")
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if ledger.load(conn, ledger.KEY, ledger.DEFAULT)["version"] != payload.version:
            raise HTTPException(409, "预算已变化，请刷新")
        ledger.save(
            conn,
            ledger.KEY,
            dict(
                monthly=payload.monthly,
                reserve=payload.reserve,
                version=payload.version + 1,
            ),
        )
        return ledger.overview(conn, ledger.period())


@router.post("/api/admin/agents/budget/settle", dependencies=[Depends(require_admin)])
def settle_budget(payload: SettleRequest):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        key = "bill." + payload.month + "." + payload.ticket
        row = ledger.load(conn, key, None)
        if not row or row["actual"] is not None:
            raise HTTPException(409, "记录不存在或已核销")
        row.update(actual=payload.actual, status="settled", settled=ledger.now_iso())
        ledger.save(conn, key, row)
        return ledger.overview(conn, payload.month)

@router.post("/api/chat/showcase")
def showcase_chat(payload: showcase.Rehearsal, request: Request):
    from ..chat_limits import chat_slot, ChatLimitError, StorageUnavailable
    with get_conn() as conn:
        uid = request.state.user_id
        showcase.authorize(conn, uid, payload.model)
        try:
            with chat_slot(conn, uid):
                return showcase.run(conn, uid, payload)
        except (ChatLimitError, StorageUnavailable) as exc:
            raise HTTPException(429, "当前繁忙，请稍后重试") from exc
