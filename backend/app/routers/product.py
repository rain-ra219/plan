from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..database import get_conn, to_json
from ..catalog import actor, load, save
from ..workflow_registry import WorkflowRegistryError, call_tool_entrypoint
from ..manual_jobs import submit_job

PRODUCT_MAIN_IMAGE_TOOL_ID = "product-main-image"
PRODUCT_MAIN_IMAGE_WORKFLOW_ID = "product-main-image"

router = APIRouter()


def product_tool_entrypoint(entrypoint_name: str, *args: Any, **kwargs: Any) -> Any:
    try:
        return call_tool_entrypoint(
            PRODUCT_MAIN_IMAGE_TOOL_ID, entrypoint_name, *args, **kwargs
        )
    except WorkflowRegistryError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class ProductMainImageRequest(BaseModel):
    product_name: str
    product_category: str = ""
    prompt: str = ""
    main_image_ratio: str = "1:1"
    main_image_resolution: Literal["1k", "2k", "4k"] | None = None
    product_image: str = Field(default="", max_length=4200000)
    reference_image: str = ""
    style_images: list[str] = Field(default_factory=list, max_length=4)


class DetailRequest(BaseModel):
    layout: Literal["auto", "haircare"] = "auto"
    planner: Literal["", "Qwen/Qwen3.8-27B"] = ""
    product_name: str = Field(min_length=1, max_length=160)
    product_category: str = Field(default="", max_length=160)
    product_image: str = Field(min_length=1, max_length=4200000)
    prompt: str = Field(default="", max_length=3000)
    references: list[str] = Field(default_factory=list, max_length=10)
    count: int = Field(default=7, ge=2, le=10)
    concept: bool = False


def mine(conn, task_id):
    identity = actor.get()
    return (
        not identity
        or not identity[1]
        or load(conn, "product-owner." + task_id, None) == list(identity)
    )


@router.get("/api/product-tasks")
def get_product_tasks(limit: int = 100) -> list[dict[str, Any]]:
    with get_conn() as conn:
        try:
            identity = actor.get()
            owner = to_json(identity) if identity and identity[1] else ""
            return call_tool_entrypoint(
                PRODUCT_MAIN_IMAGE_TOOL_ID, "listTasks", conn, limit, owner=owner
            )
        except WorkflowRegistryError:
            return []


@router.post("/api/product-tasks/main-image", status_code=202)
def create_and_run_main_image(payload: ProductMainImageRequest) -> dict[str, Any]:
    with get_conn() as conn:
        return submit_image(conn, payload)


@router.post("/api/product-tasks/detail-page", status_code=202)
def create_detail(payload: DetailRequest):
    from ..agent_actions import image_provider, validate_photo
    from tools.product_main_image.detail import enqueue

    if payload.layout == "haircare" and payload.count != 7:
        raise HTTPException(422, "洗护版式需要 7 屏")
    if not payload.product_name.strip():
        raise HTTPException(422, "请填写商品名称")
    if sum(map(len, payload.references)) > 12000000:
        raise HTTPException(422, "参考图片过大，请压缩后再试")
    for photo in [payload.product_image, *payload.references]:
        if not photo or len(photo) > 4200000:
            raise HTTPException(422, "单张图片请压缩到 3 MB 以内")
        validate_photo(photo)
    with get_conn() as conn:
        if image_provider(conn)[0] != "live":
            raise HTTPException(409, "请先配置并启用图片生成服务")
        task = product_tool_entrypoint("createTask", conn, product_name=payload.product_name,
            product_category=payload.product_category, product_image=payload.product_image,
            reference_image=payload.references, prompt=payload.prompt, main_image_ratio="1:2",
            main_image_resolution="1k")
        if actor.get():
            save(conn, "product-owner." + task["id"], list(actor.get()))
        detail = {"concept": payload.concept, "pages": [{} for _ in range(payload.count)]}
        detail["layout"] = payload.layout
        if payload.planner:
            detail["planner"] = payload.planner
        enqueue(conn, task["id"], detail, [0])
        return {"task_id": task["id"]}


@router.post("/api/product-tasks/{task_id}/detail-retry", status_code=202)
def retry_detail(task_id: str, panel: int | None = None):
    from tools.product_main_image.detail import locked, enqueue, state

    with get_conn() as conn:
        if not mine(conn, task_id):
            raise HTTPException(403, "仅允许操作本人任务")
        detail = locked(conn, task_id)
        if not detail:
            raise HTTPException(404, "详情页不存在")
        if state(conn, detail) == "running":
            raise HTTPException(409, "请等待本套生成结束")
        pages = detail["pages"]
        if not detail.get("dispatched"):
            indexes = [0]
        elif panel is not None:
            if not 1 <= panel <= len(pages):
                raise HTTPException(422, "无效屏号")
            indexes = [panel - 1]
        else:
            indexes = [k for k, p in enumerate(pages) if not p.get("url")]
        if not indexes:
            raise HTTPException(409, "全部分屏都已生成")
        enqueue(conn, task_id, detail, indexes)
        return {"task_id": task_id}


def submit_image(conn, payload: ProductMainImageRequest, *, from_chat=False):
    """Owner, product record and queue entry share the caller's transaction."""
    if not payload.product_name.strip():
        raise HTTPException(400, "请填写商品名称")
    fields = payload.model_dump(exclude={"style_images"})
    if payload.product_image or payload.style_images:
        from ..agent_actions import validate_photo, image_provider

        if not payload.product_image or payload.reference_image:
            raise HTTPException(422, "请先选择商品原图，风格参考图单独上传")
        for photo in [payload.product_image, *payload.style_images]:
            if not photo or len(photo) > 4200000:
                raise HTTPException(422, "单张图片请压缩到 3 MB 以内")
            validate_photo(photo)
        if image_provider(conn)[0] != "live":
            raise HTTPException(409, "请先配置并启用图片生成服务")
        fields["reference_image"] = payload.style_images
    task = product_tool_entrypoint("createTask", conn, **fields)
    if actor.get():
        save(conn, "product-owner." + task["id"], list(actor.get()))
    if from_chat:
        save(conn, "chat-image." + task["id"], True)
    return queue_image(conn, task["id"])


def queue_image(conn, task_id):
    try:
        return submit_job(
            conn,
            PRODUCT_MAIN_IMAGE_WORKFLOW_ID,
            [task_id],
            {"workflow_id": PRODUCT_MAIN_IMAGE_WORKFLOW_ID},
            product_task_id=task_id,
        )
    except WorkflowRegistryError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/api/product-tasks/{task_id}/generate-main-image", status_code=202)
def rerun_main_image(task_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        if load(conn, "detail-set." + task_id, None):
            raise HTTPException(409, "请在详情页任务内选择分屏")
        if conn.execute(
            "SELECT 1 FROM app_settings WHERE key=?",
            ("plan.v11.chat-image." + task_id,),
        ).fetchone():
            raise HTTPException(409, "请从问答重新生成，系统将核对当前原图和授权")
        if not mine(conn, task_id):
            raise HTTPException(403, "仅允许操作本人任务")
        return queue_image(conn, task_id)


@router.delete("/api/product-tasks/{task_id}")
def delete_main_image_task(task_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        if not mine(conn, task_id):
            raise HTTPException(403, "仅允许操作本人任务")
        if load(conn, "detail-set." + task_id, None):
            from tools.product_main_image.detail import locked, state
            if state(conn, locked(conn, task_id)) == "running":
                raise HTTPException(409, "生成期间请勿删除详情页")
        try:
            return product_tool_entrypoint("deleteTask", conn, task_id)
        except WorkflowRegistryError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/generated-assets/{asset_id}/file")
def get_generated_asset_file(asset_id: str) -> FileResponse:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT path,product_task_id FROM generated_assets WHERE id = ?",
            (asset_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="生成资产不存在")
        if not mine(conn, row["product_task_id"]):
            raise HTTPException(403, "仅允许读取本人生成结果")
        path = Path(row["path"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="生成资产文件不存在")
        return FileResponse(path)
