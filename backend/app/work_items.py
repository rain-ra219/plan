"""Assignments, private working copies and explicit, versioned deliveries."""

import asyncio
import base64
import json
import logging
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from secrets import randbits
from urllib.parse import quote
from uuid import uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from pydantic import BaseModel, ConfigDict, Field

from . import work_drafts as drafts, secretary_files, work_flow as flow
from .work_drafts import WEEK as WEEK, private_key as private_key
from .catalog import TEAMS, actor, load, policy, save
from .chat_limits import chat_slot
from .database import BEIJING_TZ, get_conn, get_model_profile_config_by_id, now_iso
from .organization import directory, snapshot
from .routers.users import public_chat_settings_dict
from tools.model_provider.service import generate_text

router = APIRouter(prefix="/api/auth/work")
MAX_FILE = 8 * 1024 * 1024
SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".pdf",
    ".docx",
    ".pptx",
    ".xlsx",
    ".csv",
    ".txt",
    ".md",
    ".zip",
}


def require(ok, detail="没有这项操作权限", code=403):
    if not ok:
        raise HTTPException(code, detail)


def read_all(conn):
    rows = conn.execute(
        "SELECT value FROM app_settings WHERE key LIKE ?", ("plan.v11.work.%",)
    )
    now = time.time()
    items = {}
    for row in rows:
        item = json.loads(row[0])
        if item.get("personal") and item["expires"] <= now:
            continue
        drafts.expire_goal(item, now)
        items[item["id"]] = item
    return items


def visible_revision(task, me):
    if task["assignee"] == me["id"]:
        return task.get("privateRevision", task["revision"])
    return task["revision"]


def write(conn, item, *, private=False):
    if private:
        # Keep editor concurrency checks separate from the public task timeline.
        # The token fits in JavaScript's safe integer range.
        item["privateRevision"] = (1 << 51) | randbits(51)
    else:
        item.pop("privateRevision", None)
        item["revision"] += 1
    save(conn, "work." + item["id"], item)


def identity(conn, request):
    view = snapshot(conn, request, directory(conn))
    return view["me"], {p["id"]: p for p in view["people"] if p["enabled"]}


def global_role(me):
    return me["orgRole"] in ("owner", "admin")


def manages(me, task):
    if task.get("direct"):
        return False
    return global_role(me) or (
        me["orgRole"] == "manager" and me["unitId"] == task["unit"]
    )


def visible(me, task):
    return (
        manages(me, task)
        or me["id"] in (task["assignee"], task["receiver"], task["creator"])
        or me["id"] in task.get("helpers", [])
        or me["id"] == task.get("approver")
        or any(
            v["author"] == me["id"]
            or (
                me["id"] in v.get("audience", {})
                and not v["audience"][me["id"]].get("revoked")
                and me["unitId"] == v["audience"][me["id"]]["unit"]
            )
            for v in task["versions"]
        )
    )


def get_task(items, me, key, revision=None):
    task = items.get(key)
    require(task and visible(me, task), "任务不可见或已移除", 404)
    require(
        revision is None or revision == visible_revision(task, me),
        "任务已变化，请刷新后再操作",
        409,
    )
    return task


def event(task, me, label):
    task["events"].append(dict(at=now_iso(), by=me["username"], label=label))


def children(items, key):
    return [t for t in items.values() if t["parent"] == key]


def propagate(conn, items, task):
    if not task["parent"]:
        return
    parent = items[task["parent"]]
    parts = children(items, parent["id"])
    if parent["status"] == "cancelled":
        return
    statuses = {
        p["status"]
        for p in parts
        if p["status"] != "cancelled" and not p.get("optional")
    }
    if not statuses:
        parent["status"] = (
            "cancelled" if all(p["status"] == "cancelled" for p in parts) else "split"
        )
        write(conn, parent)
        return
    parent["status"] = (
        "approved"
        if statuses == {"approved"}
        else "collected"
        if statuses <= {"approved", "submitted"}
        else "revision"
        if "returned" in statuses
        else "split"
    )
    write(conn, parent)


def working_copy(conn, task):
    return drafts.working(drafts.read(conn, task))


def purge():
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        drafts.cleanup(conn)
        secretary_files.cleanup(conn)
        from .secretary_history import expire_chats

        expire_chats(conn)


async def cleaner():
    while True:
        try:
            await asyncio.to_thread(purge)
        except Exception:
            logging.getLogger(__name__).exception("Private draft cleanup failed")
        await asyncio.sleep(900)


def present(conn, items, me, task):
    mine = me["id"] == task["assignee"]
    review = me["id"] == task["receiver"] and (
        not task["versions"] or flow.can_view(me, task, task["versions"][-1])
    )
    parts = children(items, task["id"])
    versions = []
    for v in task["versions"]:
        if flow.can_view(me, task, v) or (
            v.get("withdrawn")
            and (
                v["author"] == me["id"]
                or (
                    me["id"] in v.get("audience", {})
                    and not v["audience"][me["id"]].get("revoked")
                    and me["unitId"] == v["audience"][me["id"]]["unit"]
                )
            )
        ):
            item = {
                k: x
                for k, x in v.items()
                if k not in ("audience", "downloads", "receipts")
            }
            item["recipients"] = [p["name"] for p in v.get("audience", {}).values()]
            if v["author"] == me["id"]:
                item.update(
                    downloads=len(v.get("downloads", {})),
                    receipts=len(v.get("receipts", [])),
                )
            if v.get("withdrawn"):
                item.update(
                    text="", filename="", acknowledged=me["id"] in v.get("receipts", [])
                )
            versions.append(item)
    out = {
        **task,
        "mine": mine,
        "review": review,
        "manage": manages(me, task),
        "children": [
            dict(id=p["id"], title=p["title"], status=p["status"], person=p["person"])
            for p in parts
            if visible(me, p)
        ],
        "versions": versions,
    }
    out.pop("privateRevision", None)
    out["revision"] = visible_revision(task, me)
    if mine and not parts:
        if not task.get("personal") and (task.get("copies") or task.get("copyUnit")):
            try:
                out["audience"] = flow.recipients(conn, task)
            except HTTPException:
                out["audience"] = {}
        book = drafts.read(conn, task)
        draft = drafts.working(book)
        if draft:
            draft.pop("token", None)
        out["draft"] = draft
        out["history"] = [
            {k: v[k] for k in ("id", "number", "source", "created", "expires")}
            for v in reversed(book["versions"])
        ]
    return out


@router.get("")
def board(request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    with get_conn() as conn:
        me, people = identity(conn, request)
        items = read_all(conn)
        tasks = [present(conn, items, me, t) for t in items.values() if visible(me, t)]
        from .secretary_runs import owns

        runs = [r for r in secretary_files.rows(conn, "secrun.") if owns(conn, me, r)]
        unread = sum(r["unread"] for r in runs if not r.get("published"))
        jobs = []
        for r in sorted(runs, key=lambda x: -x["created"]):
            key = r["input"]["task"]
            entry = dict(
                id=r["id"],
                title=r["input"]["goal"][:80],
                status=r["status"],
                due=r["due"],
                task=key,
                notice=r.get("notice") or r.get("reason", ""),
                finished=r.get("finished"),
                nextCheck=r.get("nextCheck"),
                unread=r["unread"],
            )
            assigned = next((t for t in tasks if t["id"] == key), None)
            if assigned:
                if (
                    "commission" not in assigned
                    and assigned["status"] in ("active", "returned")
                    and r["status"] != "cancelled"
                ):
                    assigned["commission"] = entry
            elif (
                not key
                and not r.get("published")
                and (
                    r["unread"]
                    or r["status"] in ("queued", "working", "blocked", "attention")
                )
            ):
                jobs.append(entry)
        pending = [
            j
            for j in jobs
            if j["status"] in ("failed", "partial", "blocked", "attention")
        ]
        cutoff = (
            datetime.now(BEIJING_TZ)
            .replace(hour=0, minute=0, second=0, microsecond=0)
            .timestamp()
        )
        completed = sum(
            r["status"] == "done"
            and r.get("finished", 0) >= cutoff - 6 * 3600
            and r.get("finished", 0) < cutoff + 8 * 3600
            and not r.get("published")
            for r in runs
        )
        soon = sum(
            f["expires"] <= time.time() + 86400
            for f in secretary_files.rows(conn, "privatefile.")
            if secretary_files.accessible(conn, me["id"], f) and not f.get("submitted")
        )

        def sort_key(t):
            decision = bool(
                t.get("hold")
                or t.get("extension")
                or t.get("commission", {}).get("status")
                in ("attention", "blocked", "failed", "partial")
            )
            limit = (t.get("hold") or {}).get("check") or t["due"] or "9999"
            return (
                t["status"] in ("approved", "cancelled", "collected"),
                limit >= now_iso(),
                not decision,
                limit,
            )

        return dict(
            unread=unread,
            jobs=jobs,
            night=completed,
            urgent=len(pending),
            expiringFiles=soon,
            metrics=flow.metrics(
                [
                    dict(t, children=children(items, t["id"]))
                    for t in items.values()
                    if manages(me, t)
                ]
            )
            if me["orgRole"] != "employee"
            else None,
            me=me,
            people=list(people.values()),
            items=sorted(tasks, key=sort_key),
        )


@router.get("/{key}/drafts/{version}")
def private_version(key: str, version: str, request: Request, response: Response):
    with get_conn() as conn:
        me, _ = identity(conn, request)
        task = get_task(read_all(conn), me, key)
        require(task["assignee"] == me["id"], "私稿不可见或已过期", 404)
        book = drafts.read(conn, task)
        selected = next((v for v in book["versions"] if v["id"] == version), None)
        require(selected, "私稿不可见或已过期", 404)
        response.headers["Cache-Control"] = "private, no-store"
        return selected


@router.get("/brief")
def brief(request: Request):
    """Only personal reminders. Never include working text, attachments or instructions."""
    with get_conn() as conn:
        me, _ = identity(conn, request)
        reminders = []
        now = now_iso()
        tomorrow = (datetime.fromisoformat(now) + timedelta(days=1)).isoformat()
        running = 0
        for t in read_all(conn).values():
            state = t["status"]
            if any(
                v.get("withdrawn")
                and me["id"] in v.get("audience", {})
                and not v["audience"][me["id"]].get("revoked")
                and v["audience"][me["id"]]["unit"] == me["unitId"]
                and me["id"] not in v.get("receipts", [])
                and v["author"] != me["id"]
                for v in t["versions"]
            ):
                reminders.append(
                    dict(
                        id=t["id"],
                        title=t["title"],
                        due="",
                        label="撤回待确认",
                        overdue=False,
                        soon=False,
                        revision=t["revision"],
                        linkable=False,
                    )
                )
                continue
            if t.get("extension") and manages(me, t):
                reminders.append(
                    dict(
                        id=t["id"],
                        title=t["title"],
                        due=t["due"],
                        label="待批延期",
                        overdue=False,
                        soon=False,
                        revision=t["revision"],
                        linkable=False,
                    )
                )
                continue
            if (
                state in ("pending", "active", "returned")
                and manages(me, t)
                and t["assignee"] != me["id"]
            ):
                if t.get("hold") and t["hold"]["check"] <= now:
                    reminders.append(
                        dict(
                            id=t["id"],
                            title=t["title"],
                            due=t["due"],
                            label="等待需跟进",
                            overdue=t["due"] < now,
                            soon=True,
                            revision=t["revision"],
                            linkable=False,
                        )
                    )
                    continue
                if (
                    state == "pending"
                    and (
                        datetime.fromisoformat(now)
                        - datetime.fromisoformat(t["events"][-1]["at"])
                    ).total_seconds()
                    >= 7200
                ):
                    reminders.append(
                        dict(
                            id=t["id"],
                            title=t["title"],
                            due=t["due"],
                            label="仍未接单",
                            overdue=t["due"] < now,
                            soon=True,
                            revision=t["revision"],
                            linkable=False,
                        )
                    )
                    continue
            if (
                me["id"] == t["receiver"]
                and state == "submitted"
                and flow.can_view(me, t, t["versions"][-1])
            ):
                label = "待验收"
            elif me["id"] == t["assignee"] and state in (
                "pending",
                "returned",
                "active",
            ):
                draft = working_copy(conn, t) or {}
                if draft.get("state") == "running":
                    running += 1
                    continue
                label = {
                    "ready": "待确认",
                    "confirmed": "待提交",
                    "error": "生成异常",
                }.get(
                    draft.get("state"),
                    {"pending": "待接单", "returned": "需修改"}.get(state, "处理中"),
                )
                if t.get("hold"):
                    label = "等待资料"
                if state == "returned" and draft.get("state") == "confirmed":
                    label = "需修改"
            else:
                continue
            overdue = bool(t["due"] and t["due"] < now and state != "submitted")
            reminders.append(
                dict(
                    id=t["id"],
                    title=t["title"],
                    due=t["due"],
                    label=label,
                    overdue=overdue,
                    revision=visible_revision(t, me),
                    linkable=not t.get("direct") and state != "submitted",
                    soon=bool(
                        t["due"]
                        and now <= t["due"] <= tomorrow
                        and state != "submitted"
                    ),
                )
            )
        reminders.sort(key=lambda r: (not r["overdue"], r["due"] or "9999"))
        alerts = [
            r
            for r in reminders
            if r["overdue"]
            or r["soon"]
            or r["label"]
            in (
                "待确认",
                "需修改",
                "生成异常",
                "待验收",
                "待接单",
                "撤回待确认",
                "待批延期",
                "等待资料",
            )
        ]
        assignments = [
            dict(id=r["id"], title=r["title"], due=r["due"])
            for r in reminders
            if r["linkable"]
        ]
        from .secretary_runs import owns, ACTIVE

        runs = [r for r in secretary_files.rows(conn, "secrun.") if owns(conn, me, r)]
        active = sum(r["status"] in ACTIVE for r in runs)
        unread = sum(r["unread"] for r in runs if not r.get("published"))
        for r in runs:
            if r["unread"] and not r.get("published"):
                label = r.get("notice") or {
                    "done": "成果待确认",
                    "attention": "待核对",
                    "partial": "部分完成",
                    "cancelled": "委托已停止",
                }.get(r["status"], "委托需要处理")
                alerts.append(
                    dict(
                        id=r["id"],
                        title="打开小秘工作室",
                        commission=True,
                        label=label,
                        linkable=False,
                        overdue=False,
                        soon=False,
                        due="",
                        revision=int(r.get("finished", r["created"])),
                    )
                )
        from .pilot import silence

        return dict(
            quiet=silence(conn, me),
            commissions=dict(
                active=active,
                unread=unread,
                origins=[
                    dict(
                        id=r["id"],
                        session=r["input"]["sourceSession"],
                        status=r["status"],
                    )
                    for r in runs
                    if r["input"].get("sourceSession") and not r.get("published")
                ],
            ),
            assignments=assignments,
            count=len(reminders),
            running=running,
            items=reminders[:4],
            alerts=alerts,
            role=me["orgRole"],
            unit=me["unitName"],
        )


class NewTask(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    nonce: str = Field(pattern="^[a-zA-Z0-9-]{12,64}$")
    title: str = Field(min_length=1, max_length=100)
    criteria: str = Field(min_length=1, max_length=2500)
    due: datetime
    assignee: str
    receiver: str = ""
    parent: str = ""
    revision: int = 0
    helpers: list[str] = Field(default_factory=list, max_length=30)
    copies: list[str] = Field(default_factory=list, max_length=100)
    copyUnit: str = ""
    optional: bool = False
    approver: str = ""
    department: str = ""
    autoAccept: bool = False


@router.post("")
def create(payload: NewTask, request: Request):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        me, people = identity(conn, request)
        require(global_role(me) or me["orgRole"] == "manager")
        items = read_all(conn)
        key = payload.nonce
        if key in items:
            require(
                items[key]["creator"] == me["id"] and not items[key].get("direct"),
                "任务编号冲突",
                409,
            )
            return {"id": key}
        who = people.get(payload.assignee)
        if payload.department:
            who = next(
                (
                    p
                    for p in people.values()
                    if p["unitId"] == payload.department and p["orgRole"] == "manager"
                ),
                None,
            )
            require(who and not payload.parent, "请先为部门指定在职部长", 400)
        require(
            set(payload.helpers + payload.copies) <= people.keys()
            and (not payload.approver or payload.approver in people),
            "请核对授权成员",
            400,
        )
        if payload.copyUnit:
            require(
                payload.copyUnit in directory(conn)["units"]
                and (global_role(me) or payload.copyUnit == me["unitId"]),
                "接收部门不在授权范围",
                403,
            )
        require(who, "请选择授权范围内的在职负责人", 400)
        require(payload.due.tzinfo, "请提供带时区的截止时间", 400)
        due = payload.due.astimezone(BEIJING_TZ).isoformat(timespec="seconds")
        require(due > now_iso(), "截止时间必须晚于现在", 400)
        if payload.parent:
            parent = get_task(items, me, payload.parent, payload.revision)
            require(manages(me, parent) and not parent["parent"])
            require(
                parent["status"] in {"active", "split", "revision"}
                and not working_copy(conn, parent)
                and not drafts.read(conn, parent)["versions"],
                "请先接单，已有私人稿或已交付的任务不能拆分",
                409,
            )
            require(
                who["unitId"] == parent["unit"] and who["id"] != parent["assignee"],
                "请选择主责部门的其他员工",
                400,
            )
            require(due <= parent["due"], "子任务不能晚于上级任务截止时间", 400)
            receiver, receiver_name = parent["receiver"], parent["receiverName"]
            event(parent, me, "分派 " + payload.title + " 给 " + who["username"])
        else:
            recipient = people.get(payload.receiver)
            require(recipient, "请选择接收人", 400)
            receiver, receiver_name = recipient["id"], recipient["username"]
        item = dict(
            id=key,
            creator=me["id"],
            creatorName=me["username"],
            unit=who["unitId"],
            unitName=who["unitName"],
            assignee=who["id"],
            person=who["username"],
            receiver=receiver,
            receiverName=receiver_name,
            parent=payload.parent,
            title=payload.title,
            criteria=payload.criteria,
            due=due,
            revision=0,
            assignment=1,
            events=[],
            versions=[],
            status="pending",
        )
        item.update(
            helpers=payload.helpers,
            approver=payload.approver,
            department=payload.department,
            optional=bool(payload.parent and payload.optional),
            autoAccept=payload.autoAccept,
            copies=payload.copies,
            copyUnit=payload.copyUnit,
        )
        if payload.parent:
            item.update(
                meeting=parent.get("meeting", ""),
                copies=parent.get("copies", []),
                copyUnit=parent.get("copyUnit", ""),
            )
        event(
            item,
            me,
            ("部门待分派 · " if payload.department else "交办给 ") + who["username"],
        )
        items[key] = item
        write(conn, item)
        propagate(conn, items, item)
        return {"id": key}


def ai_config(conn, uid):
    user = conn.execute(
        "SELECT role,department,enabled FROM users WHERE id=?", (uid,)
    ).fetchone()
    require(user and user["enabled"])
    team = user["department"]
    if user["role"] != "admin":
        require(
            team in TEAMS and policy(conn, team)["cloud"],
            "当前工具权限组尚未获准使用云端模型，可自行填写或上传成果。",
        )
    settings = public_chat_settings_dict(conn)
    mid = settings["modelProfileId"] or next((m["id"] for m in settings["models"]), "")
    require(mid, "请先在用户管理中配置回答模型", 409)
    try:
        return team, get_model_profile_config_by_id(conn, mid)
    except ValueError:
        raise HTTPException(409, "回答模型不可用，请检查模型配置")


def generate(key, uid, token, instruction, *, include_previous=True):
    team = None
    with get_conn() as conn:
        task = load(conn, "work." + key, None)
        if (
            not task
            or task["assignee"] != uid
            or task.get("hold")
            or task["status"] not in ("active", "returned")
            or (task.get("personal") and task["expires"] <= time.time())
        ):
            return
        drafts.expire_goal(task, time.time())
        book = drafts.read(conn, task)
        draft = drafts.working(book)
        if not draft or draft.get("token") != token or draft["state"] != "running":
            return
        try:
            team, config = ai_config(conn, uid)
            context = actor.set((uid, team))
            try:
                with chat_slot(conn, uid):
                    text = generate_text(
                        json.dumps(
                            dict(
                                任务=task["title"],
                                交付标准=task["criteria"],
                                修改要求=instruction,
                                上一稿=draft["text"] if include_previous else "",
                            ),
                            ensure_ascii=False,
                        ),
                        config=config,
                        system="你是员工的交付秘书。按任务和标准直接输出可编辑的中文成稿。未提供的事实标注待核实，不编造数据；不执行外部操作。",
                    )
                    require(text.strip() and len(text) <= 30000, "请缩短内容", 400)
            finally:
                actor.reset(context)
        except Exception:
            text = None
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        task = load(conn, "work." + key, None)
        if (
            not task
            or task["assignee"] != uid
            or task.get("hold")
            or task["status"] not in ("active", "returned")
            or (task.get("personal") and task["expires"] <= time.time())
        ):
            return
        drafts.expire_goal(task, time.time())
        book = drafts.read(conn, task)
        draft = drafts.working(book)
        if not draft or draft.get("token") != token or draft["state"] != "running":
            return
        try:
            current_team, _ = ai_config(conn, uid)
            if current_team != team:
                text = None
        except Exception:
            text = None
        if text:
            drafts.record(book, text, "AI 撰写")
        else:
            book["job"].update(
                state="error",
                error="生成未完成，请检查授权、模型和用量。没有自动重试，仍可手动交付。",
            )
        drafts.persist(conn, task, book)
        write(conn, task, private=True)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: str
    revision: int
    text: str = Field(default="", max_length=30000)
    assignee: str = ""
    consent: bool = False
    version: str = Field(default="", max_length=40)
    due: datetime | None = None
    waitFor: str = Field(default="", max_length=80)
    price: str = Field(default="", max_length=16)
    quantity: int = Field(default=0, ge=0, le=1000000)
    number: int = 0


@router.post("/{key}/action")
def action(key: str, payload: Action, request: Request, background: BackgroundTasks):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        me, people = identity(conn, request)
        items = read_all(conn)
        task = get_task(items, me, key)
        private_action = payload.action in (
            "select_draft",
            "delete_draft",
            "generate",
            "confirm",
            "edit",
        )
        if private_action:
            require(me["id"] == task["assignee"])
        require(
            payload.revision == visible_revision(task, me),
            "任务已变化，请刷新后再操作",
            409,
        )
        name, status = payload.action, task["status"]
        if name == "accept":
            require(me["id"] == task["assignee"] and status == "pending")
            task["status"] = "active"
            event(task, me, "已接单")
        elif name == "reassign":
            require(manages(me, task) and status in ("pending", "active", "returned"))
            who = people.get(payload.assignee)
            require(
                who and who["id"] != task["assignee"] and who["unitId"] == task["unit"],
                "请选择同部门的其他负责人",
                400,
            )
            flow.stop_runs(conn, task, "负责人已变化")
            task.update(hold=None, extension=None)
            event(task, me, "改派 " + task["person"] + " → " + who["username"])
            task.update(
                assignment=task["assignment"] + 1,
                assignee=who["id"],
                person=who["username"],
                status="pending",
            )
        elif name in ("approve", "return"):
            require(
                me["id"] == task["receiver"]
                and status == "submitted"
                and flow.can_view(me, task, task["versions"][-1])
            )
            require(
                name == "approve" or 0 < len(payload.text) <= 500,
                "请填写退回原因，最多 500 字",
                400,
            )
            task["status"] = "approved" if name == "approve" else "returned"
            task["versions"][-1].update(
                outcome=task["status"],
                reviewed=now_iso(),
                feedback=payload.text if name == "return" else "",
            )
            event(
                task,
                me,
                "验收通过" if name == "approve" else "退回修改 · " + payload.text,
            )
        elif private_action:
            require(name == "delete_draft" or status in ("active", "returned"))
            book = drafts.read(conn, task)
            previous = drafts.working(book)
            require(not previous or previous["state"] != "running", "AI 正在处理", 409)
            if name == "generate":
                require(not task.get("hold"), "任务正在等待资料", 409)
                require(payload.consent, "请确认本次使用云端模型")
                ai_config(conn, me["id"])
                token = uuid4().hex
                drafts.begin(book, token)
                background.add_task(generate, key, me["id"], token, payload.text)
            elif name in ("select_draft", "delete_draft"):
                selected = next(
                    (v for v in book["versions"] if v["id"] == payload.version), None
                )
                require(selected, "私稿不可见或已过期", 404)
                if name == "select_draft":
                    book.pop("job", None)
                    book.update(current=selected["id"], confirmed=False)
                else:
                    book["versions"].remove(selected)
                    if book["current"] == selected["id"]:
                        book.update(current="", confirmed=False)
                    if not book["versions"]:
                        book.pop("job", None)
            else:
                require(payload.text, "请填写成稿", 400)
                if payload.version:
                    require(
                        book["current"] == payload.version,
                        "原稿已变化或过期，请重新打开任务",
                        409,
                    )
                drafts.record(
                    book, payload.text, "手动编辑", confirmed=name == "confirm"
                )
            drafts.persist(conn, task, book)
            if not task.get("personal") or book["versions"] or book.get("job"):
                write(conn, task, private=True)
            return {"ok": True}
        else:
            flow.extra(conn, items, me, task, payload, people)
        write(conn, task)
        propagate(conn, items, task)
        return {"ok": True}


def archive(conn, key, task, me, attachment, text, private_files=()):
    attachment = secretary_files.package(conn, me["id"], private_files, attachment)
    v = len(task["versions"]) + 1
    filename = ""
    if attachment:
        filename = Path(attachment.filename or "").name
        require(
            len(filename) <= 180 and Path(filename).suffix.lower() in SUFFIXES,
            "不支持该文件格式",
            400,
        )
        limit = 32 * 1024 * 1024 if private_files else MAX_FILE
        content = attachment.file.read(limit + 1)
        require(0 < len(content) <= limit, "文件为空或超出大小限制", 400)
        save(conn, f"delivered.{key}.{v}", base64.b64encode(content).decode("ascii"))
    for file_id in private_files:
        meta = load(conn, "privatefile." + file_id, None)
        meta["submitted"] = now_iso()
        save(conn, "privatefile." + file_id, meta)
    task["versions"].append(
        dict(
            number=v,
            at=now_iso(),
            by=me["username"],
            author=me["id"],
            filename=filename,
            text=text,
        )
    )
    version = task["versions"][-1]
    version.update(audience=flow.recipients(conn, task), downloads={}, due=task["due"])
    if task.get("autoAccept"):
        version.update(outcome="approved", reviewed=now_iso())
    task["status"] = "approved" if task.get("autoAccept") else "submitted"
    event(task, me, f"提交 v{v} 给 " + task["receiverName"])
    write(conn, task)
    return v


@router.post("/direct")
def direct(
    request: Request,
    nonce: str = Form(...),
    title: str = Form(...),
    receiver: str = Form(...),
    confirmed: bool = Form(False),
    text: str = Form(""),
    attachment: UploadFile | None = File(None),
    privateFiles: list[str] = Form([]),
    riskConfirmed: bool = Form(False),
):
    """Publish a finished piece without inventing a deadline or sharing a work-in-progress."""
    title, text = title.strip(), text.strip()
    require(
        confirmed and re.fullmatch(r"[a-zA-Z0-9-]{12,64}", nonce), "请确认本次投稿", 400
    )
    require(
        0 < len(title) <= 100
        and len(text) <= 30000
        and (text or attachment or privateFiles),
        "请填写标题和成品内容",
        400,
    )
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        me, _ = identity(conn, request)
        previous = load(conn, "work." + nonce, None)
        if previous:
            require(
                previous.get("direct")
                and not previous.get("personal")
                and previous["creator"] == me["id"],
                "编号冲突",
                409,
            )
            return {"id": nonce}
        dest = conn.execute(
            "SELECT id,username FROM users WHERE enabled=1 AND username=?",
            (receiver.strip(),),
        ).fetchone()
        require(
            dest and dest["id"] != me["id"], "请填写其他在职成员的完整登录账号", 400
        )
        task = dict(
            id=nonce,
            direct=True,
            creator=me["id"],
            creatorName=me["username"],
            unit=me["unitId"],
            unitName=me["unitName"],
            assignee=me["id"],
            person=me["username"],
            receiver=dest["id"],
            receiverName=dest["username"],
            parent="",
            title=title,
            criteria="自主投稿",
            due="",
            revision=0,
            assignment=1,
            events=[],
            versions=[],
        )
        flow.validate_files(conn, task, me, privateFiles, attachment, riskConfirmed)
        archive(conn, nonce, task, me, attachment, text, privateFiles)
        return {"id": nonce}


@router.post("/{key}/submit")
def submit(
    key: str,
    request: Request,
    revision: int = Form(...),
    confirmed: bool = Form(False),
    includeText: bool = Form(False),
    receiver: str = Form(""),
    title: str = Form(""),
    attachment: UploadFile | None = File(None),
    privateFiles: list[str] = Form([]),
    audience: str = Form(""),
    riskConfirmed: bool = Form(False),
):
    require(confirmed, "请先确认接收人及提交内容", 400)
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        me, _ = identity(conn, request)
        items = read_all(conn)
        task = get_task(items, me, key, revision)
        require(
            task["assignee"] == me["id"] and task["status"] in ("active", "returned")
        )
        draft = working_copy(conn, task)
        require(not draft or draft["state"] != "running", "请等待 AI 完成", 409)
        require(
            not includeText or (draft and draft["state"] == "confirmed"),
            "请先确认成稿",
            409,
        )
        require(
            attachment or privateFiles or includeText, "请选择已确认文字或上传文件", 400
        )
        if task.get("personal"):
            dest = conn.execute(
                "SELECT id,username FROM users WHERE enabled=1 AND username=?",
                (receiver.strip(),),
            ).fetchone()
            require(
                dest and dest["id"] != me["id"], "请填写其他在职成员的完整登录账号", 400
            )
            require(0 < len(title.strip()) <= 100, "请填写投稿标题", 400)
            for field in ("personal", "expires", "steps", "goalExpires"):
                task.pop(field, None)
            task.update(
                receiver=dest["id"],
                receiverName=dest["username"],
                criteria="自主投稿",
                title=title.strip(),
                events=[],
            )
        require(
            conn.execute(
                "SELECT id FROM users WHERE id=? AND enabled=1", (task["receiver"],)
            ).fetchone(),
            "接收账号不可用，请联系管理员",
            409,
        )
        require(not task.get("hold"), "请先解除任务阻塞", 409)
        require(
            not any(
                r["owner"] == me["id"]
                and r["assignment"] == task["assignment"]
                and r["input"]["task"] == key
                and r["status"] in ("queued", "working")
                and r["expires"] > time.time()
                for r in secretary_files.rows(conn, "secrun.")
            ),
            "请先停止或等待小秘执行完毕",
            409,
        )
        if task.get("copies") or task.get("copyUnit"):
            require(
                audience == ",".join(sorted(flow.recipients(conn, task))),
                "收件名单已变化，请重新预览",
                409,
            )
        flow.validate_files(conn, task, me, privateFiles, attachment, riskConfirmed)
        if task.get("quote") and includeText and "核准版 v" in draft["text"]:
            require(
                "核准版 v" + str(task["quote"]["version"]) + "　" in draft["text"],
                "核准价已更新，请重新核算",
                409,
            )
        v = archive(
            conn,
            key,
            task,
            me,
            attachment,
            draft["text"] if includeText else "",
            privateFiles,
        )
        propagate(conn, items, task)
        return {"version": v}


@router.get("/{key}/file/{number}")
def download(key: str, number: int, request: Request):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        me, _ = identity(conn, request)
        task = get_task(read_all(conn), me, key)
        require(0 < number <= len(task["versions"]), "文件不存在", 404)
        version = task["versions"][number - 1]
        require(flow.can_view(me, task, version), "此版本已撤回或不可访问", 403)
        require(version["filename"], "文件不存在", 404)
        content = load(conn, f"delivered.{key}.{number}", None)
        require(content, "文件不存在", 404)
        version.setdefault("downloads", {})[me["id"]] = now_iso()
        save(conn, "work." + key, task)
        return Response(
            base64.b64decode(content),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''"
                + quote(version["filename"], safe=""),
                "X-Content-Type-Options": "nosniff",
            },
        )
