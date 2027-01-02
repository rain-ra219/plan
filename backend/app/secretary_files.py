"""Private binary copies. Only an explicit submission creates a separate shared copy."""

import base64
import io
import json
import time
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response, UploadFile
from PIL import Image

from .catalog import load, save
from .database import get_conn
from .work_drafts import WEEK, remove

router = APIRouter(prefix="/api/auth/secretary/files")
LIMIT = 12 * 1024 * 1024


def rows(db, prefix):
    for row in db.execute(
        "SELECT value FROM app_settings WHERE key LIKE ?", ("plan.v11." + prefix + "%",)
    ):
        yield json.loads(row[0])


def store(db, uid, name, data, run="", task="", assignment=0, source="本人上传"):
    if not 0 < len(data) <= LIMIT:
        raise HTTPException(400, "单个私人文件上限为 12 MB")
    now = time.time()
    key = uuid4().hex
    meta = dict(
        id=key,
        owner=uid,
        name=name,
        bytes=len(data),
        source=source,
        run=run,
        task=task,
        assignment=assignment,
        created=now,
        expires=now + WEEK,
    )
    if Path(name).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        try:
            with Image.open(io.BytesIO(data)) as im:
                if (
                    im.format not in ("PNG", "JPEG", "WEBP")
                    or im.width * im.height > 26000000
                ):
                    raise ValueError()
                meta.update(
                    mime=Image.MIME[im.format], width=im.width, height=im.height
                )
                im.verify()
        except Exception:
            raise HTTPException(400, "图片损坏或分辨率超限") from None
    from .work_flow import risks

    meta["risks"] = risks(name, data)
    save(db, "privatefile." + key, meta)
    save(db, "privatebody." + key, base64.b64encode(data).decode())
    return meta


def accessible(db, uid, f):
    if not f or f["owner"] != uid or f["expires"] <= time.time():
        return False
    if not f["task"]:
        return True
    t = load(db, "work." + f["task"], {})
    return t.get("assignee") == uid and t["assignment"] == f["assignment"]


def fetch(db, uid, key):
    f = load(db, "privatefile." + key, None)
    if not accessible(db, uid, f):
        raise HTTPException(404, "文件不可见或已过期")
    content = load(db, "privatebody." + key, None)
    if not content:
        raise HTTPException(404, "文件不存在")
    return f, base64.b64decode(content)


def erase(db, key):
    remove(db, "privatefile." + key)
    remove(db, "privatebody." + key)


def cleanup(db):
    now = time.time()
    for f in list(rows(db, "privatefile.")):
        if f["expires"] <= now:
            erase(db, f["id"])
    for run in list(rows(db, "secrun.")):
        if run["expires"] <= now:
            remove(db, "secrun." + run["id"])


@router.post("")
def upload(request: Request, file: UploadFile):
    from .work_items import identity, SUFFIXES

    name = Path((file.filename or "").replace("\\", "/")).name
    if not name or len(name) > 160 or Path(name).suffix.lower() not in SUFFIXES:
        raise HTTPException(400, "文件类型不支持或文件名过长")
    with get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        me, _ = identity(db, request)
        return store(db, me["id"], name, file.file.read(LIMIT + 1))


@router.get("/{key}")
def download(request: Request, key: str, preview: bool = False):
    from .work_items import identity

    with get_conn() as db:
        me, _ = identity(db, request)
        f, content = fetch(db, me["id"], key)
    inline = preview and f.get("mime")
    disposition = "inline" if inline else "attachment"
    return Response(
        content,
        media_type=f["mime"] if inline else "application/octet-stream",
        headers={
            "Content-Disposition": disposition
            + "; filename*=UTF-8''"
            + quote(f["name"], safe=""),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/{key}")
def delete(request: Request, key: str):
    from .work_items import identity

    with get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        me, _ = identity(db, request)
        f = load(db, "privatefile." + key, None)
        if not accessible(db, me["id"], f):
            raise HTTPException(404, "文件不可见或已过期")
        run = load(db, "secrun." + f["run"], {}) if f["run"] else {}
        if run.get("status") in ("queued", "working"):
            raise HTTPException(409, "请先停止关联的委托")
        erase(db, key)
        return {"ok": True}


def package(db, uid, keys, attachment):
    from zipfile import ZipFile
    from fastapi import UploadFile as Upload

    if not keys:
        return attachment
    if attachment or len(keys) > 6 or len(keys) != len(set(keys)):
        raise HTTPException(400, "请只选 1 至 6 个私人文件，或单独上传外部文件")
    buf = io.BytesIO()
    with ZipFile(buf, "w") as archive:
        for i, key in enumerate(keys, 1):
            f, data = fetch(db, uid, key)
            if len(keys) == 1:
                return Upload(io.BytesIO(data), filename=f["name"])
            archive.writestr(f"{i:02d}-{f['name']}", data)
            if buf.tell() > 32 * 1024 * 1024:
                raise HTTPException(400, "文件包超过 32 MB，请减少文件")
    buf.seek(0)
    return Upload(buf, filename="已选交付文件.zip")
