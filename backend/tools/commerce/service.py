from __future__ import annotations

import time
import uuid
from decimal import Decimal
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from app.database import from_json, now_iso, to_json
from app.task_queue import assert_current_lease, bind_current_workflow_run
from .public_prices import PublicReader, collect_price
from .taobao import CommerceError, TaobaoClient, credential_state, fetch_inventory

PRICE_MAX_AGE_HOURS = 24


def begin_write(conn):
    # Fence the lease/config check and publication in the same SQLite transaction.
    if not conn.in_transaction:
        conn.execute('BEGIN IMMEDIATE')
    assert_current_lease(conn)


def new_id(prefix):
    return prefix + '_' + uuid.uuid4().hex[:16]


def start_run(conn, workflow_id, summary):
    begin_write(conn)
    run_id = new_id('run')
    conn.execute('''INSERT INTO workflow_runs(id,workflow_id,status,input_summary,started_at)
        VALUES (?,?,'running',?,?)''', (run_id, workflow_id, summary, now_iso()))
    bind_current_workflow_run(conn, run_id)
    return run_id, time.monotonic()


def finish_run(conn, run_id, started, status, output, error=''):
    begin_write(conn)
    conn.execute('''UPDATE workflow_runs SET status=?,output_summary=?,ended_at=?,duration_ms=?,error_message=? WHERE id=?''',
                 (status, to_json(output), now_iso(), int((time.monotonic() - started) * 1000), error, run_id))
    conn.commit()
    return {'workflow_run_id': run_id, 'status': status, **output, **({'error': error} if error else {})}


def shop_dict(conn, row):
    shop = dict(row)
    shop['credentials'] = credential_state(shop)
    if shop['last_status'] == 'running' and shop.get('last_run_id'):
        run = conn.execute('SELECT status,error_message FROM workflow_runs WHERE id=?', (shop['last_run_id'],)).fetchone()
        if run and run['status'] == 'failed':
            shop['last_status'] = 'failed'
            shop['last_error'] = run['error_message'] or '同步中断，原库存快照保留，请重新同步'
    return shop


def sync_inventory(conn, shop_id):
    begin_write(conn)
    shop = conn.execute('SELECT * FROM commerce_shops WHERE id=? AND enabled=1', (shop_id,)).fetchone()
    if not shop:
        raise CommerceError('店铺不存在或已停用')
    run_id, started = start_run(conn, 'commerce-inventory-sync', f'读取店铺 {shop_id} 的商品／SKU 数量')
    conn.execute('UPDATE commerce_shops SET last_attempt_at=?,last_status=?,last_error=?,last_run_id=? WHERE id=?',
                 (now_iso(), 'running', '', run_id, shop_id))
    conn.commit()
    try:
        rows, item_count = fetch_inventory(TaobaoClient(shop))
    except Exception as exc:
        message = str(exc) if isinstance(exc, CommerceError) else '库存同步异常，原快照保留'
        begin_write(conn)
        conn.execute('UPDATE commerce_shops SET last_status=?,last_error=? WHERE id=?', ('failed', message, shop_id))
        return finish_run(conn, run_id, started, 'failed', {'error': message, 'shop_id': shop_id}, message)
    begin_write(conn)
    current_shop = conn.execute('SELECT * FROM commerce_shops WHERE id=?', (shop_id,)).fetchone()
    fields = ('app_key_env', 'app_secret_env', 'session_env', 'platform')
    if not current_shop['enabled'] or any(shop[k] != current_shop[k] for k in fields):
        conn.execute("UPDATE commerce_shops SET last_status='failed',last_error=? WHERE id=?",
                     ('同步期间店铺已停用或配置变化，原快照保留', shop_id))
        return finish_run(conn, run_id, started, 'failed', {'error': '同步期间店铺配置已变化，未提交快照'}, '店铺配置已变化')
    snapshot_id, captured = new_id('stock'), now_iso()
    conn.execute('''INSERT INTO commerce_inventory_snapshots(id,shop_id,captured_at,item_count,row_count)
        VALUES (?,?,?,?,?)''', (snapshot_id, shop_id, captured, item_count, len(rows)))
    conn.executemany('''INSERT INTO commerce_inventory_rows
        (snapshot_id,item_id,sku_id,title,outer_id,properties,quantity,price,listing_status,level,modified)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
        [(snapshot_id, r['item_id'], r['sku_id'], r['title'], r['outer_id'], r['properties'], r['quantity'], r['price'],
          r['listing_status'], r['level'], r['modified']) for r in rows])
    conn.execute('''UPDATE commerce_shops SET snapshot_id=?,last_sync_at=?,last_status='success',last_error='',updated_at=? WHERE id=?''',
                 (snapshot_id, captured, captured, shop_id))
    return finish_run(conn, run_id, started, 'success', {'shop_id': shop_id, 'snapshot_id': snapshot_id,
                      'item_count': item_count, 'row_count': len(rows), 'captured_at': captured})


def save_observation(conn, competitor_id, result, *, run_id=None, sku_note=None):
    begin_write(conn)
    if sku_note is None:
        sku_note = conn.execute('SELECT sku_note FROM commerce_competitors WHERE id=?', (competitor_id,)).fetchone()['sku_note']
    observation_id = new_id('price')
    conn.execute('''INSERT INTO commerce_price_observations
        (id,competitor_id,run_id,checked_at,status,title,price,low_price,high_price,currency,price_type,source_url,evidence_json,note,sku_note)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
        (observation_id, competitor_id, run_id, now_iso(), result['status'], result.get('title', ''), result.get('price'),
         result.get('low_price'), result.get('high_price'), result.get('currency', ''), result.get('price_type', ''),
         result['source_url'], to_json(result.get('evidence', {})), result.get('note', ''), sku_note))
    return observation_id


def recent_price(checked_at):
    try:
        age = datetime.fromisoformat(now_iso()) - datetime.fromisoformat(checked_at)
        return timedelta(0) <= age <= timedelta(hours=PRICE_MAX_AGE_HOURS)
    except (TypeError, ValueError):
        return False


def observation_dict(row):
    if not row:
        return None
    result = dict(row)
    result['evidence'] = from_json(result.pop('evidence_json'), {})
    result['stale'] = not recent_price(result['checked_at'])
    return result


def capture_prices(conn, competitor_ids):
    if not 1 <= len(competitor_ids) <= 10:
        raise CommerceError('每批选择1至10个商品链接')
    targets = []
    for cid in competitor_ids:
        row = conn.execute('SELECT * FROM commerce_competitors WHERE id=? AND enabled=1', (cid,)).fetchone()
        if not row:
            raise CommerceError('竞品链接不存在或已停用')
        targets.append(dict(row))
    run_id, started = start_run(conn, 'commerce-price-capture', f'采集{len(targets)}个公开商品页面')
    conn.commit()
    results = []
    reader = PublicReader()
    for target in targets:
        current = conn.execute('SELECT enabled FROM commerce_competitors WHERE id=?', (target['id'],)).fetchone()
        if not current or not current['enabled']:
            continue
        if time.monotonic() - started > 240:
            result = {'status': 'not_run', 'source_url': target['url'], 'note': '本批达到4分钟上限，请单独重试此商品'}
        else:
            result = collect_price(target['url'], reader)
        oid = save_observation(conn, target['id'], result, run_id=run_id, sku_note=target['sku_note'])
        conn.commit()
        results.append({'competitor_id': target['id'], 'observation_id': oid, 'status': result['status'], 'note': result.get('note', '')})
    successful = sum(r['status'] in {'ok', 'range'} for r in results)
    status = 'success' if successful == len(targets) else ('partial_success' if successful else 'failed')
    error = '' if successful else '本批未取得公开价格，请查看各商品的采集状态和原因'
    return finish_run(conn, run_id, started, status, {'total': len(targets), 'captured': successful, 'results': results}, error)


def competitor_dict(conn, row):
    result = dict(row)
    latest = conn.execute('SELECT * FROM commerce_price_observations WHERE competitor_id=? ORDER BY rowid DESC LIMIT 1', (row['id'],)).fetchone()
    success = conn.execute("SELECT * FROM commerce_price_observations WHERE competitor_id=? AND status IN ('ok','range','manual') ORDER BY rowid DESC LIMIT 1", (row['id'],)).fetchone()
    result['latest'] = observation_dict(latest)
    result['last_success'] = observation_dict(success)
    result['difference'] = None
    reason = ''
    if not row['enabled']:
        reason = '商品已停用'
    elif not latest or latest['status'] not in {'ok', 'manual'} or latest['price'] is None:
        reason = '需要取得明确的单一价格'
    elif not recent_price(latest['checked_at']):
        reason = '报价已超过24小时或时间异常，请重新采集或核对'
    elif latest['price_type'] == 'practice' or urlsplit(row['url']).hostname == 'books.toscrape.com':
        reason = '练习商品不参与业务比价'
    elif not row['comparable'] or not row['sku_note']:
        reason = '请先核对规格和价格条件'
    elif latest['sku_note'] != row['sku_note']:
        reason = '规格条件已变更，请重新采集或核对'
    elif row['reference_price'] is None:
        reason = '尚未设置参考价'
    elif row['currency'] != latest['currency']:
        reason = '币种不同，不能直接比较'
    if not reason:
        result['difference'] = format(Decimal(latest['price']) - Decimal(row['reference_price']), 'f')
    result['comparison_reason'] = reason
    return result
