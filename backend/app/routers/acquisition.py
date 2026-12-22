from __future__ import annotations

from contextlib import contextmanager
import os
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.chat_limits import ChatLimitError, chat_slot
from app.database import get_conn, get_model_profile_config
from tools.acquisition import analysis, service as svc

router = APIRouter(prefix='/api/acquisition', tags=['acquisition'])
Priority = Literal['unknown', 'high', 'medium', 'low']
Confirmation = Literal['unknown', 'pending', 'confirmed']
Stage = Literal['all', 'open', 'won', 'lost', 'overdue', 'today', 'unassigned', 'unscheduled']


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)


class ContentInput(Input):
    title: str = Field(default='', max_length=200)
    body: str = Field(default='', max_length=12000)
    target_customer: str = Field(default='', max_length=500)
    product: str = Field(default='', max_length=200)
    platform: str = Field(default='', max_length=80)
    topic: str = Field(default='', max_length=500)
    source_draft_id: str | None = Field(default=None, min_length=1, max_length=100)


class ContentPatch(Input):
    revision: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, min_length=1, max_length=12000)
    target_customer: str | None = Field(default=None, max_length=500)
    product: str | None = Field(default=None, max_length=200)
    platform: str | None = Field(default=None, max_length=80)
    topic: str | None = Field(default=None, max_length=500)
    status: Literal['draft', 'reviewed', 'published'] | None = None
    published_url: str | None = Field(default=None, max_length=2000)

    @field_validator('title', 'body', 'target_customer', 'product', 'platform', 'topic', 'status', 'published_url')
    @classmethod
    def no_explicit_null(cls, value):
        if value is None:
            raise ValueError('此字段不能为 null。')
        return value


class InquiryInput(Input):
    request_id: str = Field(min_length=1, max_length=100)
    customer_name: str = Field(min_length=1, max_length=200)
    source_platform: str = Field(min_length=1, max_length=80)
    inquiry_time: str = Field(min_length=1, max_length=80)
    product_title: str = Field(default='', max_length=200)
    raw_content: str = Field(min_length=1, max_length=8000)
    source_content_id: str | None = Field(default=None, min_length=1, max_length=100)
    source_confirmation: Confirmation = 'unknown'
    source_note: str = Field(default='', max_length=2000)

    @field_validator('inquiry_time')
    @classmethod
    def valid_time(cls, value):
        return svc.timestamp(value, allow_future=False)


class LeadPatch(Input):
    revision: int = Field(ge=0)
    owner: str | None = Field(default=None, max_length=100)
    next_followup_at: str | None = Field(default=None, max_length=80)
    source_content_id: str | None = Field(default=None, min_length=1, max_length=100)
    source_confirmation: Confirmation | None = None
    source_note: str | None = Field(default=None, max_length=2000)
    summary: str | None = Field(default=None, max_length=3000)
    priority: Priority | None = None
    validity: Literal['pending', 'valid', 'invalid'] | None = None
    valid_reason: str | None = Field(default=None, max_length=2000)
    outcome: Literal['open', 'won', 'lost'] | None = None
    outcome_note: str | None = Field(default=None, max_length=2000)
    deal_reference: str | None = Field(default=None, max_length=200)
    order_id: str | None = Field(default=None, min_length=1, max_length=100)

    @field_validator('owner', 'source_confirmation', 'source_note', 'summary', 'priority', 'validity',
                     'valid_reason', 'outcome', 'outcome_note', 'deal_reference')
    @classmethod
    def no_explicit_null(cls, value):
        if value is None:
            raise ValueError('此字段不能为 null。')
        return value

    @field_validator('next_followup_at')
    @classmethod
    def valid_time(cls, value):
        return svc.timestamp(value)


class FollowupInput(Input):
    revision: int = Field(ge=0)
    note: str = Field(min_length=1, max_length=3000)
    occurred_at: str | None = Field(default=None, max_length=80)
    next_followup_at: str | None = Field(default=None, max_length=80)

    @field_validator('occurred_at')
    @classmethod
    def valid_time(cls, value):
        return svc.timestamp(value, allow_future=False)

    @field_validator('next_followup_at')
    @classmethod
    def valid_next(cls, value):
        return svc.timestamp(value)


class AnalysisInput(Input):
    revision: int = Field(ge=0)
    mode: Literal['rules', 'model']


def actor(request):
    user_id = getattr(request.state, 'user_id', '')
    if not user_id:
        raise HTTPException(401, '请先登录管理员账号。')
    return user_id


@contextmanager
def connection(write=False):
    try:
        with get_conn() as conn:
            if write:
                conn.execute('BEGIN IMMEDIATE')
            else:
                # Keep overview totals and export rows on one WAL read snapshot.
                # This connection closes before any model provider is called.
                conn.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY' if getattr(conn, 'postgres', False) else 'BEGIN')
            yield conn
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except svc.ConflictError as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get('/overview')
def overview(request: Request, date_from: str | None = Query(None, max_length=10),
             date_to: str | None = Query(None, max_length=10), source_platform: str = Query('', max_length=200)):
    actor(request)
    with connection() as conn:
        config = get_model_profile_config(conn, 'text')
        return dict(svc.overview(conn, date_from=date_from, date_to=date_to, source_platform=source_platform),
                    model_ready=bool(config.get('apiKey') and config.get('model')),
                    model=config.get('model', ''), demo_mode=os.getenv('PLAN_ACQUISITION_DEMO', '').lower() == 'true')


@router.post('/contents', status_code=201)
def create_content(payload: ContentInput, request: Request):
    actor(request)
    with connection(write=True) as conn:
        return svc.create_content(conn, payload.model_dump())


@router.patch('/contents/{cid}')
def update_content(cid: str, payload: ContentPatch, request: Request):
    actor(request)
    with connection(write=True) as conn:
        return svc.update_content(conn, cid, payload.model_dump(exclude_unset=True))


@router.get('/leads')
def list_leads(request: Request, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
               q: str = Query('', max_length=200), stage: Stage = 'all',
               validity: Literal['all', 'pending', 'valid', 'invalid'] = 'all',
               priority: Literal['all', 'unknown', 'high', 'medium', 'low'] = 'all',
               owner: str = Query('', max_length=100), source_platform: str = Query('', max_length=200),
               date_from: str | None = Query(None, max_length=10), date_to: str | None = Query(None, max_length=10)):
    actor(request)
    with connection() as conn:
        return svc.list_leads(conn, offset=offset, limit=limit, q=q.strip(), stage=stage, validity=validity, priority=priority,
                              owner=owner, date_from=date_from, date_to=date_to, source_platform=source_platform)


@router.get('/export.csv')
def export_leads(request: Request, q: str = Query('', max_length=200), stage: Stage = 'all',
                 validity: Literal['all', 'pending', 'valid', 'invalid'] = 'all',
                 priority: Literal['all', 'unknown', 'high', 'medium', 'low'] = 'all',
                 owner: str = Query('', max_length=100), source_platform: str = Query('', max_length=200),
                 date_from: str | None = Query(None, max_length=10), date_to: str | None = Query(None, max_length=10)):
    actor(request)
    with connection() as conn:
        data = svc.export_leads_csv(conn, q=q.strip(), stage=stage, validity=validity, priority=priority, owner=owner,
                                    date_from=date_from, date_to=date_to, source_platform=source_platform)
    return Response(data, media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename="acquisition-leads.csv"',
                             'Cache-Control': 'no-store'})


@router.get('/leads/{lid}')
def get_lead(lid: str, request: Request):
    actor(request)
    with connection() as conn:
        return svc.get_lead(conn, lid)


@router.post('/inquiries', status_code=201)
def create_inquiry(payload: InquiryInput, request: Request):
    user_id = actor(request)
    with connection(write=True) as conn:
        return svc.create_inquiry(conn, payload.model_dump(), user_id)


@router.patch('/leads/{lid}')
def update_lead(lid: str, payload: LeadPatch, request: Request):
    user_id = actor(request)
    with connection(write=True) as conn:
        return svc.update_lead(conn, lid, payload.model_dump(exclude_unset=True), user_id)


@router.post('/leads/{lid}/followups', status_code=201)
def add_followup(lid: str, payload: FollowupInput, request: Request):
    user_id = actor(request)
    with connection(write=True) as conn:
        return svc.add_followup(conn, lid, payload.model_dump(exclude_unset=True), user_id)


@router.post('/leads/{lid}/analyze')
def analyze(lid: str, payload: AnalysisInput, request: Request):
    user_id = actor(request)
    with connection() as conn:
        lead = svc.get_lead(conn, lid, history=False)
        if lead['revision'] != payload.revision:
            raise svc.ConflictError('线索已更新，请刷新后重试。')
        expected = svc.snapshot(lead)
        config = get_model_profile_config(conn, 'text') if payload.mode == 'model' else {}
    if payload.mode == 'model':
        if not config.get('apiKey') or not config.get('model'):
            raise HTTPException(409, '请先配置文本模型，或选择规则分析。')
        try:
            # Admission commits immediately; no SQLite write lock spans the provider request.
            with get_conn() as conn, chat_slot(conn, user_id):
                # Inquiry titles are customer-supplied, not verified product facts.
                result = analysis.analyze_model(expected['raw_content'], '', config)
        except ChatLimitError:
            raise HTTPException(429, 'AI 额度或并发已达上限，请稍后重试。') from None
        except Exception:
            raise HTTPException(502, 'AI 分析失败或返回无效结构；原线索未修改，可重试或使用规则分析。') from None
    else:
        try:
            result = analysis.analyze_rules(expected['raw_content'], '')
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    with connection(write=True) as conn:
        return svc.save_analysis(conn, lid, payload.revision, expected, result, user_id)
