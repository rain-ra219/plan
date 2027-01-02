"""ZZAI's single-submit, asynchronous image API."""

import base64
import json
import httpx
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .service import (
    ImageGenerateError,
    authorization_header,
    download_image,
    looks_like_image,
    save_asset_bytes,
)

ORIGIN = "https://api.seedance.nz"
ENDPOINT = ORIGIN + "/v1/image/generations"
MODEL = "zhenzhen-image-g-v2.6-lowprice"


def upload_reference(ref, auth):
    if not ref.startswith("data:"):
        parts = urlsplit(ref)
        if (
            parts.scheme in {"https", "http"}
            and parts.hostname
            and parts.username is None
        ):
            return ref
        raise ImageGenerateError("参考图地址无效")
    header, _, encoded = ref.partition(",")
    formats = {
        "data:image/jpeg;base64": ("jpg", "image/jpeg", b"\xff\xd8\xff"),
        "data:image/png;base64": ("png", "image/png", b"\x89PNG\r\n\x1a\n"),
    }
    if header not in formats or len(encoded) > 5600000:
        raise ImageGenerateError("请使用 4 MB 以内的 JPEG 或 PNG 图片")
    ext, mime, signature = formats[header]
    try:
        content = base64.b64decode(encoded, validate=True)
        if not content.startswith(signature):
            raise ValueError
        response = httpx.post(
            ORIGIN + "/v1/files/upload",
            headers={"Authorization": auth, "User-Agent": "PlanAI/1.0"},
            files={"file": ("reference." + ext, content, mime)},
            timeout=60,
            follow_redirects=False,
        )
        response.raise_for_status()
        body = response.json()
        url = body.get("data", body).get("url")
        if isinstance(url, str) and url.startswith("https://"):
            return url
    except httpx.HTTPStatusError as exc:
        raise ImageGenerateError(
            f"上传参考图失败（HTTP {exc.response.status_code}），未提交生图"
        ) from exc
    except (ValueError, AttributeError, httpx.HTTPError) as exc:
        raise ImageGenerateError("参考图上传失败，请检查图片和网络") from exc
    raise ImageGenerateError("上传参考图未返回有效链接")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request_json(url, auth, payload=None):
    request = urllib.request.Request(
        url,
        data=None
        if payload is None
        else json.dumps(payload, ensure_ascii=False).encode(),
        headers={
            "Authorization": auth,
            "User-Agent": "PlanAI/1.0",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(
            request, timeout=30
        ) as response:
            result = json.loads(response.read(1024 * 1024))
    except urllib.error.HTTPError as exc:
        with exc:
            raw = exc.read(8192)
        if exc.code == 403 and (b"1010" in raw or b"browser_signature_banned" in raw):
            ray = exc.headers.get("CF-Ray", "") if exc.headers else ""
            raise ImageGenerateError(
                f"ZhenZhen AI 拒绝访问（HTTP 403 / Cloudflare 1010）。请联系服务商检查访问策略。{ray}"
            ) from exc
        reason = {
            400: "请检查模型、比例和提示词参数",
            401: "请检查 API Key 和 Bearer 鉴权",
            402: "请检查账户余额",
            403: "请检查接口访问权限",
            429: "请求过于频繁或额度受限",
        }.get(exc.code, "请在服务商后台核对任务状态")
        raise ImageGenerateError(f"ZhenZhen AI HTTP {exc.code}，{reason}") from exc
    except (OSError, ValueError) as exc:
        raise ImageGenerateError(
            "ZhenZhen AI 网络或响应异常，请先核对任务记录，避免重复提交"
        ) from exc
    if not isinstance(result, dict):
        raise ImageGenerateError("ZhenZhen AI 返回格式异常")
    return result


def wait_for_result(task_id, auth):
    deadline = time.monotonic() + 600
    failures = 0
    while time.monotonic() < deadline:
        try:
            data = request_json(f"{ENDPOINT}/{task_id}", auth).get("data")
            failures = 0
        except ImageGenerateError as exc:
            cause = exc.__cause__
            if (
                failures >= 4
                or not isinstance(cause, OSError)
                or getattr(cause, "code", 503) not in (408, 429, 500, 502, 503, 504)
            ):
                raise
            failures += 1
            time.sleep(3 * failures)
            continue
        if not isinstance(data, dict):
            raise ImageGenerateError("查询响应缺少任务信息")
        status = str(data.get("status", "")).upper()
        if status == "SUCCESS":
            url = data.get("result_url")
            if not isinstance(url, str) or not url.startswith("https://"):
                raise ImageGenerateError("任务已完成，但没有有效的图片下载地址")
            return url
        if status in {"FAILURE", "FAILED", "CANCELED", "CANCELLED", "ERROR", "EXPIRED"}:
            raise ImageGenerateError("生成失败或已取消，请在服务商后台查看原因")
        if not status:
            raise ImageGenerateError("未返回任务状态")
        time.sleep(5)
    raise ImageGenerateError("等待超过 10 分钟，任务可能仍在运行")


def submit_image(prompt, ratio, config, base_url, api_key, references):
    if base_url.rstrip("/") not in {
        ORIGIN,
        ORIGIN + "/v1",
        ENDPOINT,
        ORIGIN + "/v1/images/generations",
    }:
        raise ImageGenerateError(
            "ZhenZhen AI 地址请填写 https://api.seedance.nz 或完整图片提交地址"
        )
    model = config.get("model") or MODEL
    payload = {"model": model, "prompt": prompt, "size": ratio, "n": 1}
    if model == MODEL:
        payload.update(resolution=config.get("resolution") or "2k", quality="auto")
    auth = authorization_header(api_key, base_url, "bearer")
    if references:
        if len(references) > 16:
            raise ImageGenerateError("参考图片最多 16 张")
        payload["images"] = [upload_reference(ref, auth) for ref in references]
    submitted = request_json(ENDPOINT, auth, payload)
    task_id = submitted.get("task_id") or submitted.get("id")
    if not isinstance(task_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,160}", task_id
    ):
        raise ImageGenerateError(
            "ZhenZhen AI 未返回有效任务 ID，请先核对任务记录，避免重复提交"
        )
    return task_id


def generate(prompt, ratio, config, base_url, api_key, prefix, references):
    task_id = submit_image(prompt, ratio, config, base_url, api_key, references)
    auth = authorization_header(api_key, base_url, "bearer")
    model = config.get("model") or MODEL
    try:
        url = wait_for_result(task_id, auth)
        content = download_image(url)
        if not looks_like_image(content, ""):
            raise ImageGenerateError("下载结果不是有效的 PNG、JPEG 或 WebP 图片")
        extension = (
            "jpg"
            if content.startswith(b"\xff\xd8")
            else "webp"
            if content.startswith(b"RIFF")
            else "png"
        )
        path = save_asset_bytes(content, prefix, extension)
    except (ImageGenerateError, OSError, ValueError) as exc:
        reason = (
            str(exc) if isinstance(exc, ImageGenerateError) else "图片下载或保存异常"
        )
        raise ImageGenerateError(f"ZhenZhen AI 任务 {task_id}：{reason}") from exc
    return {
        "path": str(path),
        "content_type": "image/jpeg" if extension == "jpg" else f"image/{extension}",
        "source": "api",
        "model": model,
        "provider_task_id": task_id,
    }
