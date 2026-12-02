from __future__ import annotations

from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.chat_limits import ChatLimitError, chat_slot
from app.database import get_conn, get_model_profile_config
from tools.personal_shop import service as svc

router = APIRouter(prefix='/api/personal-shop', tags=['personal-shop'])
Money = Annotated[str, Field(max_length=11)]
Text = Annotated[str, Field(max_length=1000)]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, strict=True)


class ProductInput(Input):
    name: str = Field(min_length=1, max_length=120)
    sku: str = Field(default='', max_length=80, pattern=r'^[A-Za-z0-9_-]*$')
    source_url: str = Field(default='', max_length=2000)
    supplier: str = Field(default='', max_length=120)
    variant: str = Field(default='', max_length=200)
    category: str = Field(default='', max_length=80)
    material: str = Field(default='', max_length=200)
    dimensions: str = Field(default='', max_length=200)
    package_contents: str = Field(default='', max_length=500)
    facts: str = Field(default='', max_length=4000)
    fulfillment: Literal['self', 'dropship', 'undecided'] = 'undecided'
    lead_days: int | None = Field(default=None, ge=0, le=365)
    after_sales: str = Field(default='', max_length=2000)
    material_permission: Literal['unknown', 'confirmed'] = 'unknown'
    purchase_price: Money | None = None
    sale_price: Money | None = None
    packaging_cost: Money | None = None
    shipping_cost: Money | None = None
    trial_budget: Money | None = None
    status: Literal['draft', 'testing', 'paused'] = 'draft'

    @field_validator(*svc.PRODUCT_MONEY)
    @classmethod
    def money(cls, value):
        svc.money_cents(value)
        return value

    @field_validator('source_url')
    @classmethod
    def url(cls, value):
        return svc.clean_url(value)


class ProductUpdate(Input):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    sku: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z0-9_-]*$')
    source_url: str | None = Field(default=None, max_length=2000)
    supplier: str | None = Field(default=None, max_length=120)
    variant: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, max_length=80)
    material: str | None = Field(default=None, max_length=200)
    dimensions: str | None = Field(default=None, max_length=200)
    package_contents: str | None = Field(default=None, max_length=500)
    facts: str | None = Field(default=None, max_length=4000)
    fulfillment: Literal['self', 'dropship', 'undecided'] | None = None
    lead_days: int | None = Field(default=None, ge=0, le=365)
    after_sales: str | None = Field(default=None, max_length=2000)
    material_permission: Literal['unknown', 'confirmed'] | None = None
    purchase_price: Money | None = None
    sale_price: Money | None = None
    packaging_cost: Money | None = None
    shipping_cost: Money | None = None
    trial_budget: Money | None = None
    status: Literal['draft', 'testing', 'paused'] | None = None

    @model_validator(mode='after')
    def check_changes(self):
        values = self.model_dump(exclude_unset=True)
        for key, value in values.items():
            if key in svc.PRODUCT_MONEY:
                svc.money_cents(value)
            elif key != 'lead_days' and value is None:
                raise ValueError('文本或状态不可为 null；清空文本请传空字符串。')
        if 'source_url' in values:
            self.source_url = svc.clean_url(values['source_url'])
        return self


class ExpenseInput(Input):
    category: Literal['sample', 'content', 'promotion', 'other']
    amount: Money
    note: Text = ''
    spent_on: str

    @field_validator('amount')
    @classmethod
    def money(cls, value):
        svc.money_cents(value)
        return value

    @field_validator('spent_on')
    @classmethod
    def day(cls, value):
        return svc.valid_date(value)


class ExpenseUpdate(Input):
    category: Literal['sample', 'content', 'promotion', 'other'] | None = None
    amount: Money | None = None
    note: Text | None = None
    spent_on: str | None = None

    @model_validator(mode='after')
    def check_changes(self):
        values = self.model_dump(exclude_unset=True)
        if any(value is None for value in values.values()):
            raise ValueError('支出字段不可为 null。')
        if 'amount' in values:
            svc.money_cents(values['amount'])
        if 'spent_on' in values:
            svc.valid_date(values['spent_on'])
        return self


class OrderInput(Input):
    order_no: str = Field(min_length=1, max_length=100)
    quantity: int = Field(ge=1, le=100000)
    paid_amount: Money
    refund_amount: Money = '0.00'
    cost_amount: Money | None = None
    status: Literal['pending', 'shipped', 'completed', 'cancelled'] = 'pending'
    issue: Literal['none', 'refund', 'damage', 'reship'] = 'none'
    note: Text = ''
    ordered_on: str
    tracking_no: str = Field(default='', max_length=100)

    @field_validator(*svc.ORDER_MONEY)
    @classmethod
    def money(cls, value):
        svc.money_cents(value)
        return value

    @field_validator('ordered_on')
    @classmethod
    def day(cls, value):
        return svc.valid_date(value)

    @model_validator(mode='after')
    def refund(self):
        if svc.money_cents(self.refund_amount) > svc.money_cents(self.paid_amount):
            raise ValueError('累计退款不能超过整单实付。')
        return self


class OrderUpdate(Input):
    order_no: str | None = Field(default=None, min_length=1, max_length=100)
    quantity: int | None = Field(default=None, ge=1, le=100000)
    paid_amount: Money | None = None
    refund_amount: Money | None = None
    cost_amount: Money | None = None
    status: Literal['pending', 'shipped', 'completed', 'cancelled'] | None = None
    issue: Literal['none', 'refund', 'damage', 'reship'] | None = None
    note: Text | None = None
    ordered_on: str | None = None
    tracking_no: str | None = Field(default=None, max_length=100)

    @model_validator(mode='after')
    def check_changes(self):
        for key, value in self.model_dump(exclude_unset=True).items():
            if value is None and key != 'cost_amount':
                raise ValueError('只有实际订单成本允许设为 null。')
            if key in svc.ORDER_MONEY:
                svc.money_cents(value)
            if key == 'ordered_on':
                svc.valid_date(value)
        return self


class ObservationInput(Input):
    observed_on: str
    impressions: int | None = Field(default=None, ge=0, le=1000000000)
    product_visits: int | None = Field(default=None, ge=0, le=1000000000)
    note: Text = ''

    @field_validator('observed_on')
    @classmethod
    def day(cls, value):
        return svc.valid_date(value)


class DraftInput(Input):
    kind: Literal['listing', 'note', 'faq']
    mode: Literal['template', 'ai'] = 'template'
    angle: str = Field(default='', max_length=500)


class ImportPreviewInput(Input):
    text: str = Field(min_length=1, max_length=30000)
    source_url: str = Field(default='', max_length=2000)

    @field_validator('source_url')
    @classmethod
    def url(cls, value):
        return svc.clean_url(value)


class DraftUpdate(Input):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, min_length=1, max_length=15000)
    status: Literal['draft', 'approved', 'published'] | None = None
    published_url: str | None = Field(default=None, max_length=2000)

    @model_validator(mode='after')
    def check_changes(self):
        if any(value is None for value in self.model_dump(exclude_unset=True).values()):
            raise ValueError('草稿字段不可为 null。')
        if self.published_url:
            self.published_url = svc.clean_url(self.published_url)
        return self


@contextmanager
def connection(write=False):
    try:
        with get_conn() as conn:
            if write:
                conn.execute('BEGIN IMMEDIATE')
            yield conn
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except svc.ConflictError as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


def actor(request):
    user_id = getattr(request.state, 'user_id', '')
    if not user_id:
        raise HTTPException(401, '请先登录管理员账号。')
    return user_id


@router.get('/overview')
def overview(request: Request):
    actor(request)
    with connection() as conn:
        config = get_model_profile_config(conn, 'text')
        return dict(svc.overview(conn), model_ready=bool(config.get('apiKey') and config.get('model')),
                    model_name=config.get('model', ''))


@router.post('/import-preview')
def import_preview(payload: ImportPreviewInput, request: Request):
    actor(request)
    return svc.import_preview(payload.text, payload.source_url)


@router.post('/products', status_code=201)
def create_product(payload: ProductInput, request: Request):
    actor(request)
    with connection(write=True) as conn:
        return svc.write_product(conn, payload.model_dump())


@router.put('/products/{pid}')
def update_product(pid: str, payload: ProductUpdate, request: Request):
    actor(request)
    with connection(write=True) as conn:
        return svc.write_product(conn, payload.model_dump(exclude_unset=True), pid)


@router.get('/products/{pid}')
def get_product(pid: str, request: Request):
    actor(request)
    with connection() as conn:
        return svc.detail(conn, pid)


@router.post('/products/{pid}/expenses', status_code=201)
def add_expense(pid: str, payload: ExpenseInput, request: Request):
    actor(request)
    with connection(write=True) as conn:
        return svc.add_expense(conn, pid, payload.model_dump())


@router.post('/products/{pid}/orders', status_code=201)
def add_order(pid: str, payload: OrderInput, request: Request):
    actor(request)
    with connection(write=True) as conn:
        return svc.write_order(conn, payload.model_dump(), pid=pid)


@router.put('/expenses/{eid}')
def update_expense(eid: str, payload: ExpenseUpdate, request: Request):
    actor(request)
    with connection(write=True) as conn:
        return svc.update_expense(conn, eid, payload.model_dump(exclude_unset=True))


@router.put('/orders/{oid}')
def update_order(oid: str, payload: OrderUpdate, request: Request):
    actor(request)
    with connection(write=True) as conn:
        return svc.write_order(conn, payload.model_dump(exclude_unset=True), oid=oid)


@router.post('/products/{pid}/observations', status_code=201)
def add_observation(pid: str, payload: ObservationInput, request: Request):
    actor(request)
    with connection(write=True) as conn:
        return svc.add_observation(conn, pid, payload.model_dump())


@router.post('/products/{pid}/drafts', status_code=201)
def create_draft(pid: str, payload: DraftInput, request: Request):
    user_id = actor(request)
    with connection() as conn:
        product = svc.get_product(conn, pid)
        svc.capacity(conn, 'drafts', pid)
        config = get_model_profile_config(conn, 'text') if payload.mode == 'ai' else {}
    if payload.mode == 'ai':
        if not config.get('apiKey') or not config.get('model'):
            raise HTTPException(409, '请先配置文本模型，或使用免费模板。')
        try:
            # No write lock while waiting for an external provider.
            with get_conn() as conn, chat_slot(conn, user_id):
                generated = svc.generate_ai_draft(product, payload.kind, payload.angle, config)
        except ChatLimitError:
            raise HTTPException(429, 'AI 额度或并发已达上限，请稍后重试。') from None
        except Exception:
            raise HTTPException(502, 'AI 草稿生成失败或返回无效结构，请重试或使用免费模板。') from None
    else:
        generated = svc.generate_template_draft(product, payload.kind, payload.angle)
    with connection(write=True) as conn:
        return svc.save_draft(conn, pid, payload.kind, payload.mode, payload.angle, generated, product['revision'])


@router.put('/drafts/{did}')
def update_draft(did: str, payload: DraftUpdate, request: Request):
    actor(request)
    with connection(write=True) as conn:
        return svc.update_draft(conn, did, payload.model_dump(exclude_unset=True))


@router.get('/products/{pid}/export')
def export_product(pid: str, request: Request):
    actor(request)
    with connection() as conn:
        return Response(svc.export_markdown(conn, pid), media_type='text/markdown; charset=utf-8',
                        headers={'Content-Disposition': 'attachment; filename="personal-shop-product.md"'})
