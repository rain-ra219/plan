from __future__ import annotations

import sqlite3
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.database import get_conn, now_iso
from app.task_queue import enqueue_task
from app.workflow_registry import WorkflowRegistryError, ensure_workflow_available
from tools.commerce.public_prices import normalized_url, platform_for
from tools.commerce.service import PRICE_MAX_AGE_HOURS, competitor_dict, observation_dict, save_observation, shop_dict
from tools.commerce.taobao import credential_state, env_name, money

router = APIRouter(prefix='/api/commerce', tags=['commerce'])


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class ShopInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    platform: Literal['taobao', 'tmall'] = 'taobao'
    app_key_env: str = 'TAOBAO_APP_KEY'
    app_secret_env: str = 'TAOBAO_APP_SECRET'
    session_env: str = 'TAOBAO_SHOP_SESSION'

    @field_validator('app_key_env', 'app_secret_env', 'session_env')
    @classmethod
    def validate_env(cls, value):
        return env_name(value)


class CompetitorInput(StrictModel):
    label: str = Field(min_length=1, max_length=150)
    url: str = Field(max_length=2048)
    sku_note: str = Field(default='', max_length=300)
    reference_price: str | None = None
    currency: str = Field(default='CNY', pattern=r'^[A-Z]{3}$')
    comparable: bool = False

    @field_validator('url')
    @classmethod
    def validate_url(cls, value):
        return normalized_url(value)

    @field_validator('reference_price')
    @classmethod
    def validate_price(cls, value):
        return money(value)


class ToggleInput(StrictModel):
    enabled: bool


class CaptureInput(StrictModel):
    competitor_ids: list[str] = Field(min_length=1, max_length=10)


class ManualInput(StrictModel):
    price: str
    currency: str = Field(default='CNY', pattern=r'^[A-Z]{3}$')
    note: str = Field(min_length=4, max_length=500)

    @field_validator('price')
    @classmethod
    def validate_price(cls, value):
        result = money(value)
        if result is None:
            raise ValueError('请填写价格')
        return result


def enqueue(conn, workflow, args, scope):
    if not conn.in_transaction:
        conn.execute('BEGIN IMMEDIATE')
    try:
        ensure_workflow_available(conn, workflow)
    except WorkflowRegistryError as exc:
        raise HTTPException(409, str(exc)) from None
    # One active commerce batch at a time: includes all users/tabs and prevents repeated clicks.
    if conn.execute("SELECT 1 FROM task_queue WHERE workflow_id LIKE 'commerce-%' AND status IN ('pending','running')").fetchone():
        raise HTTPException(409, '已有电商任务排队或执行中，请在运行记录查看后再提交')
    job = enqueue_task(conn, source='admin', source_key=f'commerce:{scope}:{uuid.uuid4().hex}', workflow_id=workflow,
                       payload={'args': args, 'kwargs': {}}, max_attempts=1)
    return {'job_id': job['id'], 'status': job['status'], 'poll_url': f"/api/task-queue/{job['id']}"}


@router.get('/overview')
def overview():
    with get_conn() as conn:
        conn.execute('BEGIN')
        shops = [shop_dict(conn, r) for r in conn.execute('SELECT * FROM commerce_shops ORDER BY created_at DESC')]
        competitors = [competitor_dict(conn, r) for r in conn.execute('SELECT * FROM commerce_competitors ORDER BY created_at DESC')]
        jobs = [dict(r) for r in conn.execute("SELECT id,workflow_id,workflow_run_id,status,error_message,created_at FROM task_queue WHERE workflow_id LIKE 'commerce-%' ORDER BY rowid DESC LIMIT 10")]
        from ..catalog import actor, load
        owner=actor.get()
        if owner and owner[1]:
            jobs=[r for r in jobs if load(conn,"owner."+r["id"],None)==list(owner)]
        return {'shops': shops, 'competitors': competitors, 'jobs': jobs,
                'limits': {'batch_size': 10, 'inventory_items': 2000, 'price_max_age_hours': PRICE_MAX_AGE_HOURS}}


@router.post('/shops', status_code=201)
def create_shop(payload: ShopInput):
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        if conn.execute('SELECT count(*) FROM commerce_shops').fetchone()[0] >= 30:
            raise HTTPException(409, '本版本最多保存30个店铺连接')
        sid, now = 'shop_' + uuid.uuid4().hex[:16], now_iso()
        conn.execute('''INSERT INTO commerce_shops(id,name,platform,app_key_env,app_secret_env,session_env,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?)''', (sid, payload.name, payload.platform, payload.app_key_env, payload.app_secret_env, payload.session_env, now, now))
        return shop_dict(conn, conn.execute('SELECT * FROM commerce_shops WHERE id=?', (sid,)).fetchone())


@router.put('/shops/{shop_id}')
def update_shop(shop_id: str, payload: ShopInput):
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        shop = conn.execute('SELECT * FROM commerce_shops WHERE id=?', (shop_id,)).fetchone()
        if not shop:
            raise HTTPException(404, '店铺不存在')
        if conn.execute("SELECT 1 FROM task_queue WHERE workflow_id='commerce-inventory-sync' AND status IN ('pending','running')").fetchone():
            raise HTTPException(409, '库存同步期间不能修改连接')
        identity_changed = any(shop[k] != getattr(payload, k) for k in ('platform', 'app_key_env', 'app_secret_env', 'session_env'))
        conn.execute('''UPDATE commerce_shops SET name=?,platform=?,app_key_env=?,app_secret_env=?,session_env=?,updated_at=? WHERE id=?''',
            (payload.name, payload.platform, payload.app_key_env, payload.app_secret_env, payload.session_env, now_iso(), shop_id))
        if identity_changed:
            conn.execute('''UPDATE commerce_shops SET snapshot_id=NULL,last_sync_at=NULL,last_attempt_at=NULL,
                last_run_id=NULL,last_status='not_connected',last_error='' WHERE id=?''', (shop_id,))
        return shop_dict(conn, conn.execute('SELECT * FROM commerce_shops WHERE id=?', (shop_id,)).fetchone())


@router.patch('/shops/{shop_id}')
def toggle_shop(shop_id: str, payload: ToggleInput):
    with get_conn() as conn:
        if conn.execute('UPDATE commerce_shops SET enabled=?,updated_at=? WHERE id=?', (int(payload.enabled), now_iso(), shop_id)).rowcount != 1:
            raise HTTPException(404, '店铺不存在')
        return {'enabled': payload.enabled}


@router.post('/shops/{shop_id}/sync', status_code=202)
def sync_shop(shop_id: str):
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        shop = conn.execute('SELECT * FROM commerce_shops WHERE id=? AND enabled=1', (shop_id,)).fetchone()
        if not shop:
            raise HTTPException(404, '店铺不存在或已停用')
        if not credential_state(shop)['configured']:
            raise HTTPException(409, '等待商家授权：请配置应用凭据、店铺 Session，并开通商品和 SKU 读取权限')
        return enqueue(conn, 'commerce-inventory-sync', [shop_id], shop_id)


@router.get('/shops/{shop_id}/inventory')
def inventory(shop_id: str, q: str = Query('', max_length=100), low_stock: int | None = Query(None, ge=0, le=1000000),
              limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    with get_conn() as conn:
        conn.execute('BEGIN')
        shop = conn.execute('SELECT * FROM commerce_shops WHERE id=?', (shop_id,)).fetchone()
        if not shop:
            raise HTTPException(404, '店铺不存在')
        where, args = 'snapshot_id=?', [shop['snapshot_id'] or '']
        if q:
            where += ' AND (instr(title,?)>0 OR instr(item_id,?)>0 OR instr(sku_id,?)>0 OR instr(outer_id,?)>0 OR instr(properties,?)>0)'
            args.extend([q] * 5)
        if low_stock is not None:
            where += ' AND quantity<=?'
            args.append(low_stock)
        total = conn.execute(f'SELECT count(*) FROM commerce_inventory_rows WHERE {where}', args).fetchone()[0]
        rows = conn.execute(f'SELECT * FROM commerce_inventory_rows WHERE {where} ORDER BY item_id,sku_id LIMIT ? OFFSET ?', [*args, limit, offset])
        return {'shop': shop_dict(conn, shop), 'total': total, 'rows': [dict(r) for r in rows], 'offset': offset}


@router.post('/competitors', status_code=201)
def create_competitor(payload: CompetitorInput):
    if payload.comparable and not payload.sku_note:
        raise HTTPException(400, '计算差价前请注明已核对的规格和优惠条件')
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        if conn.execute('SELECT count(*) FROM commerce_competitors').fetchone()[0] >= 200:
            raise HTTPException(409, '本版本最多保存200个商品链接')
        cid, now = 'competitor_' + uuid.uuid4().hex[:16], now_iso()
        try:
            conn.execute('''INSERT INTO commerce_competitors(id,label,url,platform,sku_note,reference_price,currency,comparable,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)''', (cid, payload.label, payload.url, platform_for(payload.url), payload.sku_note,
                                               payload.reference_price, payload.currency, int(payload.comparable), now, now))
        except sqlite3.IntegrityError:
            raise HTTPException(409, '此商品链接已保存') from None
        return competitor_dict(conn, conn.execute('SELECT * FROM commerce_competitors WHERE id=?', (cid,)).fetchone())


@router.put('/competitors/{competitor_id}')
def update_competitor(competitor_id: str, payload: CompetitorInput):
    if payload.comparable and not payload.sku_note:
        raise HTTPException(400, '计算差价前请注明已核对的规格和优惠条件')
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM commerce_competitors WHERE id=?', (competitor_id,)).fetchone()
        if not row:
            raise HTTPException(404, '竞品不存在')
        if payload.url != row['url']:
            raise HTTPException(400, '更换商品链接请新建记录，避免混淆价格历史')
        conn.execute('''UPDATE commerce_competitors SET label=?,sku_note=?,reference_price=?,currency=?,comparable=?,updated_at=? WHERE id=?''',
                     (payload.label, payload.sku_note, payload.reference_price, payload.currency, int(payload.comparable), now_iso(), competitor_id))
        return competitor_dict(conn, conn.execute('SELECT * FROM commerce_competitors WHERE id=?', (competitor_id,)).fetchone())


@router.patch('/competitors/{competitor_id}')
def toggle_competitor(competitor_id: str, payload: ToggleInput):
    with get_conn() as conn:
        if conn.execute('UPDATE commerce_competitors SET enabled=?,updated_at=? WHERE id=?', (int(payload.enabled), now_iso(), competitor_id)).rowcount != 1:
            raise HTTPException(404, '竞品不存在')
        return {'enabled': payload.enabled}


@router.post('/prices/capture', status_code=202)
def capture(payload: CaptureInput):
    ids = list(dict.fromkeys(payload.competitor_ids))
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        for cid in ids:
            if not conn.execute('SELECT 1 FROM commerce_competitors WHERE id=? AND enabled=1', (cid,)).fetchone():
                raise HTTPException(404, '竞品不存在或已停用')
        return enqueue(conn, 'commerce-price-capture', [ids], 'prices')


@router.get('/competitors/{competitor_id}/history')
def price_history(competitor_id: str, limit: int = Query(50, ge=1, le=200)):
    with get_conn() as conn:
        if not conn.execute('SELECT 1 FROM commerce_competitors WHERE id=?', (competitor_id,)).fetchone():
            raise HTTPException(404, '竞品不存在')
        return [observation_dict(r) for r in conn.execute('SELECT * FROM commerce_price_observations WHERE competitor_id=? ORDER BY rowid DESC LIMIT ?', (competitor_id, limit))]


@router.post('/competitors/{competitor_id}/manual-price', status_code=201)
def manual_price(competitor_id: str, payload: ManualInput, request: Request):
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM commerce_competitors WHERE id=? AND enabled=1', (competitor_id,)).fetchone()
        if not row:
            raise HTTPException(404, '竞品不存在或已停用')
        oid = save_observation(conn, competitor_id, {'status': 'manual', 'price': payload.price, 'currency': payload.currency,
            'price_type': 'manual', 'title': row['label'], 'source_url': row['url'], 'note': payload.note,
            'evidence': {'method': 'manual', 'recorded_by': request.state.user_id}})
        return observation_dict(conn.execute('SELECT * FROM commerce_price_observations WHERE id=?', (oid,)).fetchone())
