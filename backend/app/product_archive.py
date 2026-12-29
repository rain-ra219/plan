"""Reviewable internal catalogue, kept separate from virtual goods and model tools."""

import csv
import io
import re
from pathlib import Path
from zipfile import ZipFile

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from lxml import etree
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .catalog import load, save
from .database import get_conn, now_iso
from .routers.users import require_admin

router = APIRouter(prefix="/api/admin/archive", dependencies=[Depends(require_admin)])
KEY = "products.internal"
FIELDS = {
    "产品编号": "code",
    "SKU": "sku",
    "产品名称": "name",
    "规格": "spec",
    "品类": "category",
    "使用方法": "use",
    "注意事项": "caution",
    "管理员备注": "note",
}
ID = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$"


class Product(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(pattern=ID)
    sku: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=100)
    spec: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=80)
    use: str = Field(min_length=1, max_length=1000)
    caution: str = Field(min_length=1, max_length=1000)
    note: str = Field(default="", max_length=500)


def read(conn):
    return load(conn, KEY, dict(version=0, draft=[], live=[], history=[], audit=[]))


def visible(state):
    return [{k: v for k, v in item.items() if k != "note"} for item in state["live"]]


def xlsx(content, *, knowledge=False):
    with ZipFile(io.BytesIO(content)) as z:
        if (
            len(z.infolist()) > 500
            or sum(f.file_size for f in z.infolist()) > 20 * 1024**2
        ):
            raise ValueError("工作簿解压后过大")

        def xml(path):
            return etree.fromstring(
                z.read(path),
                etree.XMLParser(
                    resolve_entities=False, no_network=True, load_dtd=False
                ),
            )

        def text(node):
            return "".join(el.text or "" for el in node.iter("{*}t"))

        strings = (
            [text(si) for si in xml("xl/sharedStrings.xml")]
            if "xl/sharedStrings.xml" in z.namelist()
            else []
        )
        sheets = sorted(
            n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)
        )
        names = {}
        if knowledge:
            book = xml("xl/workbook.xml")
            relations = {
                el.get("Id"): el.get("Target", "")
                for el in xml("xl/_rels/workbook.xml.rels")
            }
            for tab in book.iter("{*}sheet"):
                if tab.get("state", "visible") != "visible":
                    raise ValueError("请移除隐藏工作表后再上传")
                rid = tab.get(
                    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                )
                target = relations.get(rid, "")
                names[
                    target.lstrip("/") if target.startswith("/") else "xl/" + target
                ] = tab.get("name")
            if set(names) != set(sheets):
                raise ValueError("无法核对工作表名称")
        for sheet in sheets:
            rows = []
            width = 0
            columns = "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if knowledge else "ABCDEFGH"
            sheet_xml = xml(sheet)
            if knowledge and any(
                x.get("hidden") in ("1", "true") for x in sheet_xml.iter()
            ):
                raise ValueError("请移除隐藏行列后再上传")
            for row in sheet_xml.iter("{*}row"):
                vals = {}
                for cell in row.iter("{*}c"):
                    col = re.sub(r"\d", "", cell.get("r", ""))
                    if cell.find("{*}f") is not None:
                        raise ValueError("含公式，请先粘贴为文本值")
                    kind = cell.get("t")
                    value = cell.findtext("{*}v", "")
                    if kind == "inlineStr":
                        value = text(cell)
                    elif kind == "s":
                        value = strings[int(value)]
                    elif knowledge and kind in (None, "n"):
                        pass
                    elif value:
                        raise ValueError("请把单元格保存为文本，防止编号丢失前导零")
                    if value:
                        if col not in list(columns):
                            raise ValueError("表格超出模板列")
                        width = max(width, columns.index(col) + 1)
                        vals[col] = value
                if vals:
                    rows.append((row.get("r"), [vals.get(k, "") for k in columns]))
                if len(rows) > 501:
                    raise ValueError("每张表最多 500 条")
            if rows:
                if knowledge:
                    yield names[sheet], [(n, r[:width]) for n, r in rows]
                else:
                    yield Path(sheet).stem, rows


def tables(file):
    data = file.file.read(5 * 1024**2 + 1)
    if len(data) > 5 * 1024**2:
        raise ValueError("单文件不得超过 5 MB")
    name = (file.filename or "").lower()
    if name.endswith(".xlsx"):
        yield from xlsx(data)
    elif name.endswith(".csv"):
        try:
            body = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            body = data.decode("gb18030")
        rows = []
        for n, r in enumerate(csv.reader(io.StringIO(body), strict=True), 1):
            if any(r):
                rows.append((n, r))
            if len(rows) > 501:
                raise ValueError("每张表最多 500 条")
        if rows:
            yield "CSV", rows
    else:
        raise ValueError("仅接受 .xlsx 或 .csv")


def check(items):
    seen = set()
    names = {}
    for p in items:
        code = p["code"].casefold()
        sku = p["sku"].casefold()
        if sku in seen:
            raise ValueError("SKU 重复：" + p["sku"])
        seen.add(sku)
        identity = p["name"], p["category"]
        if names.setdefault(code, identity) != identity:
            raise ValueError("同编号的名称或品类不一致：" + p["code"])
    if len(names) > 100 or len(items) > 500:
        raise ValueError("最多 100 款、500 个规格")


def merge(base, rows):
    check(rows)
    merged = {p["sku"].casefold(): p for p in base}
    for p in rows:
        key = p["sku"].casefold()
        if key in merged and merged[key]["code"] != p["code"]:
            raise ValueError("不能把已有 SKU 转给其他编号：" + p["sku"])
        merged[key] = p
    check(merged.values())
    return list(merged.values())


@router.get("")
def archive():
    with get_conn() as conn:
        return read(conn)


@router.post("/preview")
def preview(files: list[UploadFile] = File(...)):
    if len(files) > 20 or sum(f.size or 0 for f in files) > 10 * 1024**2:
        raise HTTPException(413, "每批最多 20 张表格文件，总计 10 MB")
    errors = []
    rows = []
    sources = []
    for file in files:
        start = len(rows)
        try:
            for sheet, table in tables(file):
                header = [h.strip() for h in table[0][1]]
                while header and not header[-1]:
                    header.pop()
                if header not in (list(FIELDS), list(FIELDS)[:-1]):
                    raise ValueError("列名或顺序与模板不一致")
                for n, cells in table[1:]:
                    if len(rows) >= 500 or len(errors) >= 20:
                        raise ValueError("已达本批行数或错误报告上限")
                    label = f"{file.filename} · {sheet} 第 {n} 行"
                    if len(cells) > 8 or (len(header) == 7 and any(cells[7:])):
                        errors.append(label + "：多余列")
                        continue
                    try:
                        p = Product.model_validate(
                            dict(zip(FIELDS.values(), cells))
                        ).model_dump()
                    except ValidationError as exc:
                        bad = {e["loc"][0] for e in exc.errors()}
                        errors.append(
                            label
                            + "：请检查"
                            + "、".join(k for k, v in FIELDS.items() if v in bad)
                        )
                        continue
                    rows.append(p)
                    sources.append(label)
            if start == len(rows):
                errors.append(f"{file.filename}：没有有效数据")
        except Exception as exc:
            errors.append(
                f"{file.filename}："
                + (
                    str(exc)
                    if type(exc) is ValueError
                    else "无法解析，请检查格式和编码"
                )
            )
    with get_conn() as conn:
        state = read(conn)
    try:
        merge(state["draft"], rows)
    except ValueError as exc:
        errors.append(str(exc))
    return dict(version=state["version"], items=rows, sources=sources, errors=errors)


class Change(BaseModel):
    version: int
    items: list[Product] = Field(default_factory=list, max_length=500)
    sku: str = ""
    target: int = 0


@router.post("/{action}")
def apply(action: str, payload: Change, request: Request):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        state = read(conn)
        if payload.version != state["version"]:
            raise HTTPException(409, "档案已经变化，请刷新后重新核对")
        if action == "save" and payload.items:
            try:
                state["draft"] = merge(
                    state["draft"], [p.model_dump() for p in payload.items]
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
        elif action == "remove" and payload.sku:
            state["draft"] = [p for p in state["draft"] if p["sku"] != payload.sku]
        elif action == "restore":
            old = next(
                (h for h in state["history"] if h["version"] == payload.target), None
            )
            if not old:
                raise HTTPException(404, "未找到版本")
            state["draft"] = old["items"]
        elif action == "publish":
            if state["draft"] == state["live"]:
                raise HTTPException(409, "没有待发布的变化")
            state["live"] = state["draft"]
            state["history"] = [
                dict(version=state["version"] + 1, at=now_iso(), items=state["live"]),
                *state["history"],
            ][:10]
        elif action == "discard":
            state["draft"] = state["live"]
        else:
            raise HTTPException(400, "请选择有效操作")
        state["version"] += 1
        state["audit"] = [
            dict(
                action=action,
                at=now_iso(),
                user=request.state.user_id,
                version=state["version"],
            ),
            *state["audit"],
        ][:50]
        save(conn, KEY, state)
        return state


def image_key(sku):
    return "product-photo." + sku


class Reference(BaseModel):
    photo: str = Field(max_length=2800000)
    version: int


@router.put("/reference/{sku}")
def bind_reference(sku: str, payload: Reference):
    from .agent_actions import validate_photo, fingerprint

    validate_photo(payload.photo)
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        state = read(conn)
        row = next((p for p in visible(state) if p["sku"] == sku), None)
        if not row or not state["history"] or state["history"][0]["version"] != payload.version:
            raise HTTPException(409, "产品已变更，请刷新后重新选择")
        save(conn, image_key(sku), dict(product=fingerprint(row), photo=payload.photo))
        conn.execute("DELETE FROM app_settings WHERE key=?", ("plan.v11.product-preview." + sku,))
        return {"bound": bool(payload.photo)}
