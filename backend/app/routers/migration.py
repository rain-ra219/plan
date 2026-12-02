"""Admin-only adapter for the local Windows Qianfan migration worker."""
from __future__ import annotations

import http.client
import json
import os
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool


LOCAL_ADMIN_ORIGINS = {'http://127.0.0.1:3000', 'http://localhost:3000'}
WORKER_ORIGIN = 'http://127.0.0.1:4318'


def local_action(request: Request) -> None:
    if request.method == 'POST' and os.getenv('PLAN_MIGRATION_MODE') == 'local_only':
        raise HTTPException(409, '搬家须在已登录店铺的 Windows 电脑上操作。')
    if request.method == 'POST' and request.headers.get('origin') not in LOCAL_ADMIN_ORIGINS:
        raise HTTPException(403, '请从本机 Plan AI 管理后台操作。')


router = APIRouter(prefix='/api/migration', tags=['migration'], dependencies=[Depends(local_action)])
Offer = Annotated[str, Field(pattern=r'^[0-9]{6,18}$')]


class Source(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source: Offer


class Prepare(Source):
    markup: float = Field(ge=0, le=1000, allow_inf_nan=False)
    stockCap: int = Field(ge=0, le=1000000)
    mediaAllowed: StrictBool


class Review(Source):
    confirmed: StrictBool
    decision: Literal['draft', 'submit']


def worker(action: str = '', body: dict | None = None) -> dict:
    # Fixed local destination; never pass through browser credentials, URLs or headers.
    host = os.getenv('PLAN_MIGRATION_HOST', '127.0.0.1')
    if host not in {'127.0.0.1', 'host.docker.internal'}:
        raise HTTPException(503, '本机搬家服务地址配置有误。')
    conn = http.client.HTTPConnection(host, 4318, timeout=65 if body is not None else 5)
    try:
        headers = {'Host': '127.0.0.1:4318', 'Accept': 'application/json'}
        if body is not None:
            headers.update({'Origin': WORKER_ORIGIN, 'Content-Type': 'application/json'})
        conn.request('GET' if body is None else 'POST', '/api/browser-migration' + action,
                     body=None if body is None else json.dumps(body), headers=headers)
        result = conn.getresponse()
        data = json.loads(result.read(256 * 1024))
        if not isinstance(data, dict):
            raise ValueError('invalid response')
        if result.status not in {200, 202}:
            raise HTTPException(result.status if result.status in {400, 403, 404, 409, 422} else 502,
                                str(data.get('error') or '搬家服务未完成操作。')[:400])
        if data.get('skuRulesVersion') != 2 or not isinstance(data.get('status'), str):
            raise HTTPException(502, '请确认运行的是支持表单复查的千帆搬家服务。')
        return data
    except (OSError, http.client.HTTPException, ValueError):
        raise HTTPException(503, '无法读取本机搬家服务，请确认服务已启动。已发起的操作请先刷新状态再处理。') from None
    finally:
        conn.close()


@router.get('')
def state():
    if os.getenv('PLAN_MIGRATION_MODE') == 'local_only':
        return {'status': 'local_only', 'busy': False, 'browser': False, 'pendingReviews': []}
    return worker()


@router.post('/prepare', status_code=202)
def prepare(payload: Prepare):
    if not payload.mediaAllowed:
        raise HTTPException(400, '请确认本次商品图可用于千帆店铺。')
    return worker('', {**payload.model_dump(), 'reviewMode': True, 'fixedStock': True})


@router.post('/sign-in')
def open_browser():
    return worker('/sign-in', {})


@router.post('/focus')
def focus(payload: Source):
    return worker('/focus', payload.model_dump())


@router.post('/review', status_code=202)
def review(payload: Review):
    if not payload.confirmed:
        raise HTTPException(400, '请先复查当前千帆商品表单。')
    return worker('/review', payload.model_dump())


@router.post('/check')
def check(payload: Source):
    return worker('/check', payload.model_dump())
