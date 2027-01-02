from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from typing import Any
from app.telemetry import record_usage
from app.secrets import resolve_secret
from .breaker import ModelProviderError, TemporaryFailure, CircuitOpen, attempt, identity


def _request_origin(url: str) -> tuple[str, str, int]:
    try:
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            raise ValueError
        port = parts.port if parts.port is not None else (443 if parts.scheme == "https" else 80)
        return parts.scheme.lower(), parts.hostname.lower(), port
    except ValueError:
        raise ModelProviderError("模型 API 地址必须为无内嵌凭据的 HTTP(S) URL") from None


class _SameOriginRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _request_origin(req.full_url) != _request_origin(newurl):
            # A redirect must not forward credentials or request data to another service.
            raise ModelProviderError("模型 API 重定向到其他服务，已拒绝；请核对配置的 API 地址")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def generate_text(
    prompt: str,
    config: dict[str, str] | None = None,
    images: list[str] | None = None,
    system: str = "",
) -> str:
    config = config or {}
    api_key = (config.get("apiKey") or config.get("api_key") or "").strip()
    base_url = (config.get("baseUrl") or config.get("base_url") or "https://api.siliconflow.cn/v1/chat/completions").strip()
    model = (config.get("model") or "Qwen/Qwen3.6-27B").strip()
    auth_mode = (config.get("authMode") or config.get("auth_mode") or "bearer").strip().lower()

    if not api_key:
        raise ModelProviderError("模型 API 未配置：apiKey 为空")
    if not model:
        raise ModelProviderError("模型 API 未配置：model 为空")

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for image in clean_images(images):
        content.append({"type": "image_url", "image_url": {"url": image}})

    messages: list[dict[str, Any]] = []
    if system.strip():
        messages.append({"role": "system", "content": system.strip()})
    messages.append({"role": "user", "content": content})

    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
    }
    if config.get("_demo_plan"):
        payload.update(max_tokens=512)
        if "deepseek" in model.lower() or "qwen" in model.lower():
            payload["thinking"] = {"type":"disabled"}
    if config.get("_skill_planning"):
        payload["max_tokens"]=256
    if config.get("_secretary_run"):
        payload["max_tokens"] = 2400
        if "deepseek" in model.lower():
            payload["thinking"] = {"type": "disabled"}
    try:
        options = {"timeout": 12} if config.get("_skill_planning") else ({"timeout": 25} if config.get("_demo_plan") else {})
        if config.get("_detail_plan") and images:
            options = {"timeout": 420}
            if model == "Qwen/Qwen3.8-27B" and urlsplit(base_url).hostname == "api.siliconflow.cn":
                payload["enable_thinking"] = False
        body = post_json(chat_completion_endpoint(base_url), payload, api_key, auth_mode, **options)
    except CircuitOpen:
        fallback = config.get("_fallback")
        if not callable(fallback) or images:
            raise
        backup = fallback()
        if not backup:
            raise
        from app.telemetry import record
        record("fallback_profile",backup["profileId"])
        backup["_skill_planning"]=bool(config.get("_skill_planning"))
        return generate_text(prompt, config=backup, system=system)
    result = json.loads(body.decode("utf-8", errors="replace"))
    record_usage(model, result.get("usage"))
    text = extract_text(result)
    if not text:
        raise ModelProviderError("模型 API 返回为空")
    return text.strip()


def describe_image(image: str, question: str, config: dict[str, str] | None = None) -> str:
    return generate_text(question, config=config, images=[image])


def describe_images(images: list[str], question: str, config: dict[str, str] | None = None) -> str:
    return generate_text(question, config=config, images=images)


def post_json(endpoint_url: str, payload: dict[str, Any], api_key: str, auth_mode: str, *, timeout: int = 120) -> bytes:
    _request_origin(endpoint_url)
    purpose = "embedding" if "input" in payload else "rerank" if "documents" in payload else "text"
    key = identity(endpoint_url, str(payload.get("model","")),purpose)
    with attempt(key):
        from app.model_budget import meter
        with meter(endpoint_url,payload,purpose) as receipt:
            receipt["body"] = _send(endpoint_url,payload,api_key,auth_mode,timeout=timeout)
            return receipt["body"]


def _send(endpoint_url, payload, api_key, auth_mode, *, timeout=120):
    request = urllib.request.Request(
        endpoint_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": authorization_header(api_key, auth_mode),
        },
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.build_opener(_SameOriginRedirect()).open(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (408,429) or 500 <= exc.code < 600:
            raise TemporaryFailure(f"Model API HTTP {exc.code}") from exc
        raise ModelProviderError(f"Model API HTTP {exc.code}") from exc
    except OSError as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        raise TemporaryFailure(f"Model API network error after {elapsed} ms") from exc


def chat_completion_endpoint(base_url: str) -> str:
    clean = (base_url or "https://api.siliconflow.cn/v1/chat/completions").strip().rstrip("/")
    if clean.endswith("/chat/completions"):
        return clean
    return f"{clean}/chat/completions"


def authorization_header(api_key: str, auth_mode: str) -> str:
    key = resolve_secret(api_key)
    if key.lower().startswith("bearer "):
        return key
    if auth_mode == "raw":
        return key
    return f"Bearer {key}"


def clean_images(images: list[str] | None) -> list[str]:
    if not images:
        return []
    return [item.strip() for item in images if isinstance(item, str) and item.strip()]


def extract_text(result: Any) -> str:
    choices = result.get("choices") if isinstance(result, dict) else None
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(message, dict):
            return content_to_text(message.get("content"))
    return content_to_text(result)


def content_to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content")
                if text:
                    parts.append(str(text))
        return "\n".join(parts)
    if isinstance(value, dict):
        text = value.get("text") or value.get("content") or value.get("output_text")
        return str(text) if text else ""
    return str(value)
