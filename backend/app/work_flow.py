"""Organization workflow. Keep private bodies out of assignments, reporting and notifications."""

import io
import re
from decimal import Decimal
from zipfile import ZipFile, BadZipFile

from fastapi import HTTPException
from .catalog import load
from .database import now_iso, BEIJING_TZ
from .organization import directory, profile
from . import secretary_files as files


def enabled(db):
    org = directory(db)
    return {
        p["id"]: dict(
            id=p["id"],
            username=p["username"],
            **profile(org, p["id"], p["role"], p["department"]),
        )
        for p in db.execute(
            "SELECT id,username,role,department FROM users WHERE enabled=1"
        )
    }


def recipients(db, task):
    users = enabled(db)
    ids = list(dict.fromkeys([task["receiver"], *task.get("copies", [])]))
    unit = task.get("copyUnit")
    if unit:
        members = [k for k, p in users.items() if p["unitId"] == unit]
        if not members:
            raise HTTPException(409, "接收部门当前没有在职人员，请核对")
        ids = list(dict.fromkeys([*ids, *members]))
    if any(i not in users for i in ids):
        raise HTTPException(409, "接收账号已停用，请先核对收件范围")
    return {i: dict(name=users[i]["username"], unit=users[i]["unitId"]) for i in ids}


def can_view(me, task, v):
    uid = me["id"]
    if v.get("withdrawn"):
        return False
    if v["author"] == uid:
        return True
    if "audience" not in v:
        return task["receiver"] == uid
    return (
        uid in v["audience"]
        and not v["audience"][uid].get("revoked")
        and me["unitId"] == v["audience"][uid]["unit"]
    )


def risks(name, data):
    result = []
    ext = name.lower().rsplit(".", 1)[-1]
    if ext in ("docx", "xlsx", "pptx", "zip"):
        try:
            with ZipFile(io.BytesIO(data)) as z:
                if ext == "zip":
                    return ["压缩包内文件请逐一人工核对"]
                if (
                    len(z.infolist()) > 800
                    or sum(x.file_size for x in z.infolist()) > 26 * 1024**2
                ):
                    return ["文件较大，未完成内容检查"]
                for path in z.namelist():
                    low = path.lower()
                    if any(
                        x in low
                        for x in (
                            "comments",
                            "notesSlides".lower(),
                            "externallinks",
                            "embeddings",
                            "vbaproject",
                        )
                    ):
                        result.append("含批注、备注、外部数据或嵌入对象")
                    if low.endswith((".xml", ".rels")):
                        raw = z.read(path)
                        if re.search(
                            rb'(?:state=["\'](?:hidden|veryHidden)|hidden=["\'](?:1|true)|show=["\']0)',
                            raw,
                        ):
                            result.append("含隐藏内容，请核对工作表和行列")
                        if re.search(rb'TargetMode=["\']External', raw):
                            result.append("含外部链接")
                        if b"<w:del " in raw or b"<w:ins " in raw:
                            result.append("含修订痕迹")
        except (BadZipFile, ValueError, RuntimeError, OSError, EOFError):
            result.append("无法检查文件内部内容")
    elif ext in ("pdf", "csv", "txt", "md"):
        result.append("请人工检查文本、链接及敏感信息")
    elif ext in ("jpg", "jpeg", "webp", "png"):
        result.append("请核对包装、规格和图片文字")
    return list(dict.fromkeys(result))


def stop_runs(db, task, reason):
    from .secretary_runs import finish, commit, ACTIVE
    from . import work_drafts as drafts

    for r in list(files.rows(db, "secrun.")):
        if r["input"]["task"] == task["id"] and r["status"] in (*ACTIVE, "blocked"):
            finish(r, "cancelled", reason + "，已停止后续动作。已发送请求可能计费。")
            commit(db, r)
    book = drafts.read(db, task)
    if book.get("job", {}).get("state") == "running":
        book["job"].update(state="error", error=reason + "，已停止接收结果。")
        drafts.persist(db, task, book)


def date(value):
    if not value or not value.tzinfo:
        raise HTTPException(400, "请填写带时区的有效时间")
    result = value.astimezone(BEIJING_TZ).isoformat(timespec="seconds")
    if result <= now_iso():
        raise HTTPException(400, "请选择未来时间")
    return result


def extra(db, items, me, t, p, people):
    from .work_items import require, manages, event, children, write

    k = p.action
    manager = manages(me, t)
    mine = t["assignee"] == me["id"]
    active = t["status"] in ("active", "pending", "returned")
    if k == "withdraw":
        require(t["versions"] and t["status"] in ("submitted", "approved") and mine)
        v = t["versions"][-1]
        require(
            v["author"] == me["id"] and not v.get("withdrawn") and p.text,
            "请说明撤回原因",
            400,
        )
        v.update(withdrawn=now_iso(), reason=p.text, receipts=[])
        t["status"] = "returned"
        event(t, me, f"撤回 v{v['number']} · {p.text}。请停止使用已下载的文件。")
        return
    if k == "receipt":
        require(0 < p.number <= len(t["versions"]))
        v = t["versions"][p.number - 1]
        require(
            v.get("withdrawn") and me["id"] in v.get("audience", {t["receiver"]: 1})
        )
        if me["id"] not in v["receipts"]:
            v["receipts"].append(me["id"])
            event(t, me, "已确认停止使用撤回版本 v" + str(v["number"]))
        return
    require(not t.get("direct"))
    if k == "reviewer":
        require(
            manager
            and p.text
            and t["status"] not in ("approved", "cancelled")
            and p.assignee in people
        )
        dest = people[p.assignee]
        event(
            t,
            me,
            "变更验收人 · "
            + t["receiverName"]
            + " → "
            + dest["username"]
            + " · "
            + p.text,
        )
        if t["status"] == "submitted":
            t["status"] = "returned"
            event(t, me, "接收范围变更，请本人重新核对并提交，旧版未转交新接收人")
        t.update(receiver=dest["id"], receiverName=dest["username"])
    elif k == "cancel":
        require(
            manager
            and t["status"] not in ("approved", "cancelled", "submitted", "collected")
        )
        require(p.text, "请填写取消原因", 400)
        for part in [t, *children(items, t["id"])]:
            if part["status"] in ("approved", "submitted", "cancelled"):
                continue
            stop_runs(db, part, "任务取消")
            part.update(status="cancelled", hold=None, extension=None)
            event(part, me, "任务取消 · " + p.text)
            if part is not t:
                write(db, part)
    elif k == "hold":
        require((mine or manager or me["id"] in t.get("helpers", [])) and active)
        require(p.text and p.waitFor, "请写明等待对象和缺失资料", 400)
        check = date(p.due)
        require(check <= t["due"], "检查时间不能晚于任务截止时间", 400)
        t["hold"] = dict(reason=p.text, who=p.waitFor, check=check)
        event(t, me, "等待 " + p.waitFor + " · " + p.text)
    elif k == "clear":
        require((manager or mine) and active and t.get("hold"))
        t.pop("hold")
        event(t, me, "资料已补齐 · " + p.text)
    elif k == "extend":
        require(mine and active and p.text)
        due = date(p.due)
        require(due > t["due"], "延期时间须晚于当前截止时间", 400)
        t["extension"] = dict(reason=p.text, due=due)
        event(t, me, "申请延期至 " + due[:16] + " · " + p.text)
    elif k == "reject":
        require(manager and t.get("extension") and p.text and active)
        t.pop("extension")
        event(t, me, "驳回延期 · " + p.text)
    elif k == "reschedule":
        require(manager and (active or t["status"] in ("split", "revision")))
        change = (
            t.get("extension")
            if p.due is None
            else dict(due=date(p.due), reason=p.text)
        )
        require(
            change and change["reason"] and change["due"] > now_iso(),
            "请填写时间及原因",
            400,
        )
        due = change["due"]
        if t["parent"]:
            require(due <= items[t["parent"]]["due"], "请先调整上级任务的期限", 409)
        require(
            all(
                c["due"] <= due
                for c in children(items, t["id"])
                if c["status"] != "cancelled"
            ),
            "子任务时间超出该期限",
            409,
        )
        t.setdefault("originalDue", t["due"])
        event(
            t, me, "改期 " + t["due"][:16] + " → " + due[:16] + " · " + change["reason"]
        )
        t.update(due=due, extension=None)
    elif k == "price":
        require(
            active
            and (manager or me["id"] == t.get("approver"))
            and not t.get("direct")
        )
        require(
            p.text
            and len(p.text) <= 36
            and p.quantity
            and re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", p.price)
            and Decimal(p.price) > 0,
            "核准名称限 36 字，请填写正数单价和数量",
            400,
        )
        old = t.get("quote")
        if old:
            t.setdefault("quoteHistory", []).append(old)
        t["quote"] = dict(
            name=p.text,
            quantity=p.quantity,
            price=f"{Decimal(p.price):.2f}",
            by=me["username"],
            at=now_iso(),
            version=1 + (old or {}).get("version", 0),
        )
        event(t, me, "更新核准报价 v" + str(t["quote"]["version"]))
        from .secretary_runs import commit, finish
        import time

        for run in list(files.rows(db, "secrun.")):
            if (
                run["input"]["task"] != t["id"]
                or "quote" not in run["steps"]
                or run["status"] not in ("done", "blocked")
                or run["expires"] <= time.time()
            ):
                continue
            if run["assignment"] != t["assignment"] or run["owner"] != t["assignee"]:
                continue
            if (
                run["input"].get("followPrice")
                and t.get("privateRevision") == run.get("savedRevision")
                and run["status"] == "done"
            ):
                run["status"] = "queued"
                run.pop("finished", None)
                run["steps"]["quote"]["status"] = "waiting"
                run["steps"]["review"]["status"] = "waiting"
                run["notice"] = "核准价格更新，等待重新核算"
            else:
                finish(run, "blocked", "核准价格已更新，请核对新版")
            commit(db, run)
    elif k == "handoff":
        require(
            manager
            and active
            and people.get(p.assignee)
            and people[p.assignee]["unitId"] == t["unit"]
        )
        require(p.assignee != t["assignee"] and p.text)
        stop_runs(db, t, "已交接")
        who = people[p.assignee]
        event(t, me, "交接 " + t["person"] + " → " + who["username"] + " · " + p.text)
        t.update(
            assignee=who["id"],
            person=who["username"],
            assignment=t["assignment"] + 1,
            status="pending",
            hold=None,
            extension=None,
        )
    else:
        raise HTTPException(400, "不支持的操作")


def validate_files(db, t, me, keys, attachment, ack):
    warnings = []
    for key in keys:
        meta, data = files.fetch(db, me["id"], key)
        if meta.get("priceVersion"):
            origin = load(db, "work." + meta["task"], {})
            if origin.get("quote", {}).get("version") != meta["priceVersion"]:
                raise HTTPException(409, "报价单已过时，请选择新核准版")
        if meta.get("superseded"):
            raise HTTPException(409, "该文件已被新版资料替代，请核对最新版本")
        warnings.extend(meta.get("risks", []))
        if meta.get("needsReview"):
            warnings.append("生成内容仍有未处理的质检问题")
    if attachment:
        content = attachment.file.read(8 * 1024 * 1024 + 1)
        attachment.file.seek(0)
        warnings += risks(attachment.filename or "", content)
    warnings = [
        v for v in warnings if not v.startswith(("请人工检查文本", "请核对包装"))
    ]
    if warnings and not ack:
        raise HTTPException(409, "请先核实文件 · " + "、".join(dict.fromkeys(warnings)))


def metrics(tasks):
    rows = [
        t
        for t in tasks
        if not t.get("personal") and not t.get("direct") and not t["children"]
    ]
    due = [t for t in rows if t["due"] <= now_iso() and t["status"] != "cancelled"]
    graded = [t for t in rows if t["versions"] and t["versions"][0].get("outcome")]

    def on_time(t, key):
        return any(
            not v.get("withdrawn")
            and v.get("outcome") == "approved"
            and v["at"] <= t.get(key, t["due"])
            for v in t["versions"]
        )

    return dict(
        total=len(rows),
        due=len(due),
        onTime=sum(on_time(t, "due") for t in due),
        original=sum(on_time(t, "originalDue") for t in due),
        graded=len(graded),
        passed=sum(
            t["versions"][0].get("outcome") == "approved"
            and not t["versions"][0].get("withdrawn")
            for t in graded
        ),
        cancelled=sum(t["status"] == "cancelled" for t in rows),
        accepted=sum(t["status"] == "approved" for t in rows),
        meeting=sum(bool(t.get("meeting")) for t in rows),
    )


def revoke_membership(db, uid):
    """Invalidate prior role grants even if the user later rejoins the same unit."""
    from .catalog import save
    from .work_items import read_all, write
    from .secretary_runs import finish, commit, ACTIVE

    for run in list(files.rows(db, "secrun.")):
        if run["owner"] == uid and run["status"] in ACTIVE:
            finish(
                run,
                "blocked",
                "岗位或账号有变动，已停止后续动作。请由新负责人重新核准。",
            )
            commit(db, run)
    for t in read_all(db).values():
        changed = False
        for v in t["versions"]:
            if uid in v.get("audience", {}):
                v["audience"][uid]["revoked"] = True
                changed = True
        if not t.get("direct"):
            if t["assignee"] == uid and t["status"] in (
                "pending",
                "active",
                "returned",
            ):
                stop_runs(db, t, "岗位变更")
                t.update(
                    assignment=t["assignment"] + 1,
                    assignee="",
                    person="待交接",
                    status="pending",
                    hold=None,
                    extension=None,
                )
                t["events"].append(
                    dict(at=now_iso(), by="组织管理", label="岗位变更 · 待重新分派")
                )
                changed = True
            if t.get("approver") == uid:
                t["approver"] = ""
                changed = True
            for field in ("helpers", "copies"):
                if uid in t.get(field, []):
                    t[field] = [x for x in t[field] if x != uid]
                    changed = True
        if changed:
            write(db, t)
    for m in list(files.rows(db, "minutes.")):
        if uid in m["audience"]:
            m["audience"].remove(uid)
            save(db, "minutes." + m["id"], m)
