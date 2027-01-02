"""Company directory. Reporting lines never confer system or tool access."""
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .catalog import catalog, load, save
from .database import get_conn

router = APIRouter(prefix="/api/auth/organization")
DEFAULT_UNITS = {"commerce": "电商部", "finance": "财务部", "hr": "人事部"}
TITLES = {"admin": "系统管理员", "owner": "老板", "manager": "部长", "employee": "员工"}


def directory(conn):
    return load(conn, "organization", {"version": 0, "units": DEFAULT_UNITS.copy(), "members": {}})


def persist(conn, org):
    org["version"] += 1
    save(conn, "organization", org)


def profile(org, uid, role, department):
    if role == "admin":
        return dict(orgRole="admin", unitId="", unitName="平台管理")
    # Existing staff inherit their original department until explicitly assigned.
    unit, position = org["members"].get(uid, [department, "employee"])
    return dict(orgRole=position, unitId=unit, unitName="公司" if position == "owner" else org["units"].get(unit, "未分配"))


def account_changed(conn, uid, *, remove=False, disabled=False, previous_group=None):
    org = directory(conn)
    members = org["members"]
    if disabled or remove:
        from .work_flow import revoke_membership
        revoke_membership(conn,uid)
    if remove:
        members.pop(uid,None)
    elif previous_group is not None:
        members.setdefault(uid, [previous_group, "employee"])
    if disabled and uid in members:
        members[uid][1] = "employee"
    persist(conn, org)


def snapshot(conn, request, org, preview=""):
    uid = request.state.user_id
    rows = conn.execute("SELECT id,username,role,department,enabled FROM users ORDER BY username").fetchall()
    people = {r["id"]: dict(id=r["id"], username=r["username"], enabled=bool(r["enabled"]),
                            **profile(org, r["id"], r["role"], r["department"])) for r in rows}
    if request.state.user_role == "admin" and uid not in people:
        # Local bootstrap and maintenance token can exist before the first account.
        people[uid] = dict(id=uid, username=request.state.username, enabled=True,
                           **profile(org, uid, "admin", ""))
    me = people.get(uid)
    if not me or not me["enabled"] or (me["orgRole"] == "admin") != (request.state.user_role == "admin"):
        raise HTTPException(403, "账号权限已变更，请重新登录")
    if preview:
        if me["orgRole"] != "admin":
            raise HTTPException(403, "仅系统管理员可预览成员首页")
        me = people.get(preview)
        if not me or not me["enabled"] or me["orgRole"] == "admin":
            raise HTTPException(400, "请选择已启用的业务账号")
        uid = preview
    role = me["orgRole"]
    company = role in ("admin", "owner")
    visible = [p for p in people.values() if company or p["id"] == uid or
               (role == "manager" and me["unitId"] and p["unitId"] == me["unitId"])]
    if role == "admin":
        for row in rows:
            people[row["id"]]["toolGroup"] = row["department"]
    heads = {p["unitId"]: p["username"] for p in people.values() if p["orgRole"] == "manager" and p["enabled"]}
    units = [dict(id=k, name=v, head=heads.get(k, ""), builtin=k in DEFAULT_UNITS)
             for k, v in org["units"].items() if company or k == me["unitId"]]
    result = dict(version=org["version"] if company else 0, me=me, units=units, people=visible)
    if preview:
        result["tools"] = catalog(conn, next(r for r in rows if r["id"] == preview))
    return result


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    action: Literal["create", "rename", "remove", "assign"]
    unitId: str = ""
    name: str = Field(default="", max_length=40)
    userId: str = ""
    position: Literal["owner", "manager", "employee"] = "employee"


@router.get("")
def organization(request: Request, preview: str = ""):
    with get_conn() as conn:
        return snapshot(conn, request, directory(conn), preview)


@router.post("")
def change(payload: Change, request: Request):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        org = directory(conn)
        view = snapshot(conn, request, org)
        actor = view["me"]["orgRole"]
        if actor not in ("admin", "owner"):
            raise HTTPException(403, "仅系统管理员和老板可维护组织")
        if org["version"] != payload.version:
            raise HTTPException(409, "组织信息已变更，请刷新后重新操作")
        units, members = org["units"], org["members"]
        unit = payload.unitId
        if payload.action != "create" and unit not in units and not (payload.action == "assign" and not unit):
            raise HTTPException(404, "部门不存在")
        if payload.action in ("create", "rename"):
            name = " ".join(payload.name.split())
            if not name:
                raise HTTPException(400, "请填写部门名称")
            if payload.action == "create":
                unit = "dept_" + uuid4().hex
            if any(k != unit and v.casefold() == name.casefold() for k, v in units.items()):
                raise HTTPException(409, "部门名称已存在")
            units[unit] = name
        elif payload.action == "remove":
            if unit in DEFAULT_UNITS or any(p["unitId"] == unit for p in view["people"]):
                raise HTTPException(409, "只能删除没有成员的自建部门")
            del units[unit]
        else:
            target = next((p for p in view["people"] if p["id"] == payload.userId), None)
            if not target:
                raise HTTPException(404, "成员不存在")
            position = payload.position
            if target["orgRole"] == "admin":
                raise HTTPException(403, "系统管理员始终拥有全局权限，无需分配业务岗位")
            if actor != "admin" and "owner" in (target["orgRole"], position):
                raise HTTPException(403, "只有系统管理员可调整老板岗位")
            if position != "employee" and not target["enabled"]:
                raise HTTPException(400, "停用账号不能担任管理岗位")
            if position == "owner":
                unit = ""
            if position == "manager":
                if not unit:
                    raise HTTPException(400, "请先选择部长所属部门")
                for person in view["people"]:
                    if person["orgRole"] == "manager" and person["unitId"] == unit:
                        members[person["id"]] = [unit, "employee"]
            if target["unitId"]!=unit:
                from .work_flow import revoke_membership
                revoke_membership(conn,payload.userId)
            members[payload.userId] = [unit, position]
        persist(conn, org)
        return snapshot(conn, request, org)
