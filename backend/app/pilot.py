"""Voluntary time study. Store measurements, never private instructions or artifacts."""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from fastapi import APIRouter, Request
from .database import get_conn, now_iso, BEIJING_TZ
from .catalog import load, save
from . import work_items as work, secretary_files as files
from .work_items import require

router = APIRouter(prefix="/api/auth/work/pilot")


class Measure(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str
    phase: Literal["baseline", "trial"]
    category: Literal["文案", "报价", "设计", "会议", "培训", "其他"]
    difficulty: Literal["普通", "复杂"]
    minutes: int = Field(ge=1, le=50000)
    rework: int = Field(ge=0, le=50000)
    overhead: int = Field(ge=0, le=50000)
    nudges: int = Field(ge=0, le=1000)
    cost: float | None = Field(default=None, ge=0, le=1000000, allow_inf_nan=False)
    firstSeconds: int | None = Field(default=None, ge=1, le=86400)
    ai: Literal["无委托", "按约可用", "逾期或不可用", "尚未到期"]
    consent: bool


def leaves(db, me):
    tasks = work.read_all(db)
    parents = {t["parent"] for t in tasks.values()}
    return {
        k: t
        for k, t in tasks.items()
        if not t.get("direct") and k not in parents and work.visible(me, t)
    }


@router.post("")
def measure(p: Measure, request: Request):
    with get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        me, _ = work.identity(db, request)
        t = leaves(db, me).get(p.task)
        require(
            t and me["id"] == t["assignee"] and p.consent,
            "仅主责人可自愿提交本人的时间样本",
        )
        key = "measure." + p.task
        previous = load(db, key, None)
        require(
            not previous or previous["uid"] == me["id"], "原主责已有记录，请先核对", 409
        )
        save(
            db,
            key,
            dict(**p.model_dump(exclude={"consent"}), uid=me["id"], at=now_iso()),
        )
        return {"ok": True}


@router.delete("/{key}")
def forget(key: str, request: Request):
    from .work_drafts import remove

    with get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        me, _ = work.identity(db, request)
        require(load(db, "measure." + key, {}).get("uid") == me["id"])
        remove(db, "measure." + key)
        return {"ok": True}


def aggregate(rows, tasks):
    now = now_iso()
    report = {}
    for phase in ("baseline", "trial"):
        data = [r for r in rows if r["phase"] == phase]
        closed = [r for r in data if tasks[r["task"]]["status"] == "approved"]
        ai = [r for r in data if r["ai"] in ("按约可用", "逾期或不可用")]
        total = sum(r["minutes"] + r["overhead"] + r["rework"] for r in data)
        first = {}
        for r in sorted(data, key=lambda x: x["at"]):
            if r.get("firstSeconds"):
                first.setdefault(r["uid"], r["firstSeconds"])
        report[phase] = dict(
            count=len(data),
            days=len({r["at"][:10] for r in data}),
            due=sum(
                tasks[r["task"]]["due"] <= now
                and tasks[r["task"]]["status"] != "cancelled"
                for r in data
            ),
            approved=len(closed),
            people=len(set(r["uid"] for r in data)),
            minutes=total,
            avg=round(total / len(closed), 1) if closed else None,
            cost=round(sum(r["cost"] for r in data), 2)
            if data and all(r.get("cost") is not None for r in data)
            else None,
            ai=len(ai),
            autonomous=sum(r["nudges"] == 0 and r["ai"] == "按约可用" for r in ai),
            first=len(first),
            fast=sum(v <= 180 for v in first.values()),
        )
    return report


@router.get("")
def dashboard(request: Request):
    with get_conn() as db:
        me, _ = work.identity(db, request)
        tasks = leaves(db, me)
        mine = []
        samples = []
        for r in files.rows(db, "measure."):
            if r["uid"] == me["id"]:
                mine.append({k: v for k, v in r.items() if k != "uid"})
            if r["task"] in tasks and work.manages(me, tasks[r["task"]]):
                samples.append(r)
        groups = {r["category"] + " · " + r["difficulty"] for r in samples}
        return dict(
            mine=mine,
            report=aggregate(samples, tasks) if me["orgRole"] != "employee" else None,
            groups={
                g: aggregate(
                    [
                        r
                        for r in samples
                        if r["category"] + " · " + r["difficulty"] == g
                    ],
                    tasks,
                )
                for g in sorted(groups)
            },
        )


class Settings(BaseModel):
    paused: bool = False
    cap: int = Field(default=0, ge=0, le=10000)
    version: int = 0


@router.get("/policy")
def policy_view(request: Request):
    with get_conn() as db:
        me, _ = work.identity(db, request)
        require(me["orgRole"] == "admin")
        return summary(db)


def summary(db):
    cfg = load(db, "pilot.policy", Settings().model_dump())
    ledger = load(db, "pilot.usage." + now_iso()[:10], {})
    return dict(**cfg, used=sum(ledger.values()))


@router.post("/policy")
def change_policy(p: Settings, request: Request):
    from .secretary_runs import commit, finish, ACTIVE

    with get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        me, _ = work.identity(db, request)
        require(me["orgRole"] == "admin")
        require(summary(db)["version"] == p.version, "设置已有变化，请刷新", 409)
        save(
            db, "pilot.policy", dict(paused=p.paused, cap=p.cap, version=p.version + 1)
        )
        if p.paused:
            for r in list(files.rows(db, "secrun.")):
                if r["status"] in ACTIVE:
                    finish(
                        r,
                        "blocked",
                        "管理员暂停自主委托。请由本人接手，已发出的模型请求可能计费。",
                    )
                    commit(db, r)
        return summary(db)


def reserve(db, r):
    cfg = summary(db)
    if cfg["paused"] or (cfg["cap"] and cfg["used"] >= cfg["cap"]):
        return False
    key = "pilot.usage." + now_iso()[:10]
    ledger = load(db, key, {})
    ledger[r["owner"]] = ledger.get(r["owner"], 0) + 1
    save(db, key, ledger)
    return True


class Quiet(BaseModel):
    start: int = Field(ge=0, le=23)
    end: int = Field(ge=0, le=23)


@router.post("/quiet")
def quiet(p: Quiet, request: Request):
    with get_conn() as db:
        me, _ = work.identity(db, request)
        save(db, "quiet." + me["id"], p.model_dump())
        return {"ok": True}


def silence(db, me):
    q = load(db, "quiet." + me["id"], {"start": 0, "end": 0})
    hour = datetime.now(BEIJING_TZ).hour
    a, b = q["start"], q["end"]
    return (hour >= a or hour < b) if a > b else a <= hour < b


class Setup(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    unit: str
    role: str = Field(min_length=2, max_length=140)
    rules: str = Field(default="", max_length=1200)
    examples: list[str] = Field(default_factory=list, max_length=3)
    correction: str = Field(default="", max_length=1600)
    confirm: bool = False
    version: int = 0


@router.post("/setup")
def setup(payload: Setup, request: Request):
    from .organization import directory
    from .secretary_preferences import STRUCTURE, clean

    with get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        me, _ = work.identity(db, request)
        require(
            work.global_role(me)
            or me["orgRole"] == "manager"
            and me["unitId"] == payload.unit
        )
        require(payload.unit in directory(db)["units"], "请选择现有部门", 400)
        key = "unitPractice." + payload.unit
        saved = load(db, key, {})
        if payload.confirm:
            require(
                saved.get("version", 0) == payload.version,
                "部门做法已更新，请刷新",
                409,
            )
            require(
                not payload.examples and not payload.correction, "不要保存历史原稿", 400
            )
            row = dict(
                unit=payload.unit,
                role=clean(payload.role),
                rules=clean(payload.rules),
                at=now_iso(),
                version=payload.version + 1,
                by=me["username"],
            )
            save(db, key, row)
            return row
        require(
            all(len(example) <= 2500 for example in payload.examples),
            "每个样例最多 2500 字",
            400,
        )
        rules = list(
            dict.fromkeys(
                val
                for k, val in STRUCTURE.items()
                if sum(k in example for example in payload.examples) >= 2
                or k in payload.correction
            )
        )
        return dict(
            role=payload.role,
            rules="。".join(rules)
            or saved.get("rules", "先核对交付要求，标注待核实事项。"),
            version=saved.get("version", 0),
        )


@router.get("/setup")
def onboarding(request: Request):
    from .organization import directory

    with get_conn() as db:
        me, people = work.identity(db, request)
        require(me["orgRole"] in ("admin", "owner", "manager"))
        return [
            dict(
                id=k,
                name=name,
                people=sum(p["unitId"] == k for p in people.values()),
                manager=next(
                    (
                        p["username"]
                        for p in people.values()
                        if p["unitId"] == k and p["orgRole"] == "manager"
                    ),
                    "",
                ),
                practice=load(db, "unitPractice." + k, None),
            )
            for k, name in directory(db)["units"].items()
            if work.global_role(me) or k == me["unitId"]
        ]
