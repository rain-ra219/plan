from __future__ import annotations

import math
from datetime import timedelta
from decimal import Decimal

from app.database import from_json, now_iso, to_json
from .imports import current_records, day, source
from .service import new_id
from .taobao import CommerceError


def batches(conn, source_id):
    return [{**dict(row), 'metadata': from_json(row['metadata_json'], {})} for row in conn.execute('''
        SELECT id,source_id,kind,filename,status,row_count,metadata_json,created_by,created_at,committed_at,commit_seq,reverted_at,reverted_by
        FROM commerce_imports WHERE source_id=? AND status IN ('committed','reverted') ORDER BY commit_seq DESC''', (source_id,))]


def coverage_complete(imports, start, end):
    intervals = sorted((b['metadata']['period_start'], b['metadata']['period_end']) for b in imports
                       if b['kind'] == 'orders' and b['status'] == 'committed' and b['metadata'].get('complete_period'))
    cursor = start
    for left, right in intervals:
        if day(right) < cursor:
            continue
        if day(left) > cursor:
            return False
        cursor = max(cursor, day(right) + timedelta(days=1))
        if cursor > end:
            return True
    return cursor > end


def todo_dict(row):
    result = dict(row)
    result['evidence'] = from_json(result.pop('evidence_json'), {})
    return result


def report(conn, source_id, lookback=7):
    if lookback not in {7, 30}:
        raise CommerceError('销量窗口只支持7天或30天')
    origin = source(conn, source_id)
    imports = batches(conn, source_id)
    catalog = {r['external_sku']: r for r in current_records(conn, source_id, 'catalog')}
    stock = current_records(conn, source_id, 'stock')
    orders = current_records(conn, source_id, 'orders')
    stock_batch = next((b for b in imports if b['kind'] == 'stock' and b['status'] == 'committed'), None)
    as_of = day(stock_batch['metadata']['as_of'] if stock_batch else now_iso()[:10])
    end, start = as_of - timedelta(days=1), as_of - timedelta(days=lookback)
    covered = coverage_complete(imports, start, end)
    fresh = stock_batch is not None and 0 <= (day(now_iso()[:10]) - as_of).days <= 1
    window_orders = [r for r in orders if start.isoformat() <= r['order_date'] <= end.isoformat()]
    quantities = {}
    paid_total, amount_missing, refunds, paid_lines = Decimal(0), 0, 0, 0
    for row in window_orders:
        if row['status'] not in {'paid', 'shipped', 'completed'}:
            continue
        quantities[row['external_sku']] = quantities.get(row['external_sku'], 0) + row['quantity'] - row['refunded_qty']
        refunds += row['refunded_qty']
        paid_lines += 1
        if row['paid_amount'] is None:
            amount_missing += 1
        else:
            paid_total += Decimal(row['paid_amount'])
    issues = []
    if not catalog:
        issues.append('尚未导入商品与SKU映射')
    if not stock_batch:
        issues.append('尚未导入可用库存快照')
    elif not fresh:
        issues.append('库存快照已超过1天或时间异常，仅供历史分析，不生成补货待办')
    if not covered:
        issues.append(f'缺少{start}至{end}完整订单期间声明，无法可靠估算日均销量')
    unmapped = sorted({r['external_sku'] for r in stock + orders if r['external_sku'] not in catalog})
    if unmapped:
        issues.append(f'{len(unmapped)}个SKU缺少商品映射，请核对后补充商品表')
    external_by_internal = {}
    for row in catalog.values():
        external_by_internal.setdefault(row['sku'], []).append(row['external_sku'])
    shared = {external for values in external_by_internal.values() if len(values) > 1 for external in values}
    if shared:
        issues.append('同一来源存在多个平台SKU映射同一内部SKU，请核对共享库存；这些SKU暂不单独建议补货')
    stock_ids = {r['external_sku'] for r in stock}
    missing_stock = sorted(set(catalog) - stock_ids)
    if missing_stock:
        issues.append(f'{len(missing_stock)}个商品没有库存记录，不能按零库存处理')
    items = []
    for inventory in stock:
        code = inventory['external_sku']
        item = catalog.get(code)
        row = {**inventory, 'sku': item['sku'] if item else None, 'title': item['title'] if item else code,
               'net_units': quantities.get(code, 0), 'daily_units': None, 'cover_days': None,
               'risk': 'unknown', 'suggested_qty': None, 'reason': '', 'catalog_batch_id': item['_batch_id'] if item else None}
        if not item:
            row['reason'] = '缺少SKU映射'
        elif code in shared:
            row['reason'] = '存在共享SKU，请先核对库存口径'
        elif not covered:
            row['reason'] = '订单期间不完整'
        elif not fresh:
            row['reason'] = '库存已过期'
        elif row['net_units'] <= 0:
            row['risk'], row['reason'] = 'no_sales', '期间内无有效销量，不能按零日均推算补货'
        else:
            daily = Decimal(row['net_units']) / lookback
            horizon = item['lead_days'] + item['safety_days']
            cover = Decimal(inventory['available_qty']) / daily
            target = math.ceil(daily * horizon)
            arrival_days = (day(inventory['incoming_date']) - as_of).days if inventory['incoming_qty'] else None
            due_incoming = inventory['incoming_qty'] if arrival_days is not None and 0 <= arrival_days <= horizon else 0
            suggestion = max(0, target - inventory['available_qty'] - due_incoming)
            before_arrival = bool(due_incoming and cover < arrival_days)
            urgent = inventory['available_qty'] == 0 or before_arrival or (cover < item['lead_days'] and suggestion > 0)
            row.update(daily_units=round(float(daily), 3), cover_days=round(float(cover), 2),
                       lead_days=item['lead_days'], safety_days=item['safety_days'], target_qty=target,
                       due_incoming_qty=due_incoming, suggested_qty=suggestion,
                       risk='urgent' if urgent else 'replenish' if suggestion else 'normal',
                       reason='可用库存为零，请优先核对在途到货和缺货处理' if inventory['available_qty'] == 0 else
                              '在途到货前可能缺货，优先核对加急或调拨' if before_arrival else
                              '需核对补货，建议量按交期与安全天数估算' if suggestion else '按当前平均销量暂未触发补货规则')
        items.append(row)
    priority = {'urgent': 0, 'replenish': 1, 'unknown': 2, 'no_sales': 3, 'normal': 4}
    items.sort(key=lambda r: (priority[r['risk']], r['external_sku']))
    todos = [todo_dict(r) for r in conn.execute('SELECT * FROM commerce_todos WHERE source_id=? ORDER BY updated_at DESC,id', (source_id,))]
    return {'source': origin, 'as_of': as_of.isoformat(), 'generated_at': now_iso(), 'window_start': start.isoformat(),
            'window_end': end.isoformat(), 'lookback': lookback, 'complete_period_declared': covered, 'inventory_fresh': fresh,
            'issues': issues, 'unmapped_skus': unmapped[:100], 'missing_stock_skus': missing_stock[:100],
            'summary': {'catalog_skus': len(catalog), 'stock_skus': len(stock), 'order_lines': len(window_orders),
                        'paid_lines': paid_lines, 'net_units': sum(quantities.values()), 'refunded_units': refunds,
                        'reported_paid_amount': format(paid_total, 'f'), 'amount_missing_lines': amount_missing,
                        'risk_skus': sum(r['risk'] in {'urgent', 'replenish'} for r in items)},
            'items': items, 'todos': todos, 'imports': imports[:50],
            'definitions': ['订单按下单日期统计，排除未付款和取消；有效件数=购买数量−已退款件数。',
                            '实付金额为已提供的订单明细金额合计，未扣退款、运费和成本，不代表利润。',
                            '库存按来源独立计算，不跨店铺相加；可用库存不再重复扣减待发货订单。',
                            '最近完整7/30天平均销量用于估算，不考虑大促、新品和断货造成的需求偏差。',
                            '订单期间完整性由导入者声明，系统不能证明平台导出无遗漏。']}


def event(conn, todo_id, actor, action, detail):
    conn.execute('INSERT INTO commerce_todo_events(todo_id,actor,action,detail_json,created_at) VALUES (?,?,?,?,?)',
                 (todo_id, actor, action, to_json(detail), now_iso()))


def evaluate(conn, source_id, actor, lookback=7):
    conn.execute('BEGIN IMMEDIATE')
    data = report(conn, source_id, lookback)
    conditions = {}
    if data['issues']:
        conditions['data_quality'] = ('核对数据完整性与更新日期', 'warning', {'issues': data['issues'], 'as_of': data['as_of']})
    for row in data['items']:
        if row['risk'] in {'urgent', 'replenish'}:
            conditions['stock:' + row['external_sku']] = (f"核对补货：{row['title']}", row['risk'],
                {**row, 'as_of': data['as_of'], 'window_start': data['window_start'], 'window_end': data['window_end'],
                 'data_mode': data['source']['data_mode']})
    old = {r['rule_key']: dict(r) for r in conn.execute('SELECT * FROM commerce_todos WHERE source_id=?', (source_id,))}
    for key, (title, severity, evidence) in conditions.items():
        if key not in old:
            tid = new_id('todo')
            conn.execute('''INSERT INTO commerce_todos(id,source_id,rule_key,title,severity,evidence_json,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?)''', (tid, source_id, key, title, severity, to_json(evidence), now_iso(), now_iso()))
            event(conn, tid, actor, 'created', {'reason': title})
        else:
            todo = old[key]
            reopen = not todo['condition_active'] and todo['status'] in {'resolved', 'dismissed'}
            conn.execute('''UPDATE commerce_todos SET title=?,severity=?,evidence_json=?,condition_active=1,
                status=?,updated_at=? WHERE id=?''', (title, severity, to_json(evidence), 'open' if reopen else todo['status'], now_iso(), todo['id']))
            if reopen:
                event(conn, todo['id'], actor, 'reopened', {'reason': '风险消失后再次触发'})
    for key, todo in old.items():
        if key not in conditions and todo['condition_active']:
            conn.execute('UPDATE commerce_todos SET condition_active=0,updated_at=? WHERE id=?', (now_iso(), todo['id']))
            event(conn, todo['id'], actor, 'condition_cleared', {'reason': '本次规则已不再触发，保留人工处理状态'})
    return {'created': len(set(conditions) - set(old)), 'active_conditions': len(conditions), 'evaluated_at': now_iso()}


def update_todo(conn, todo_id, values, actor):
    conn.execute('BEGIN IMMEDIATE')
    old = conn.execute('SELECT * FROM commerce_todos WHERE id=?', (todo_id,)).fetchone()
    if not old:
        raise CommerceError('待办不存在')
    if values['status'] in {'resolved', 'dismissed'} and len(values['note'].strip()) < 4:
        raise CommerceError('关闭或忽略待办前请填写至少4字处理说明')
    if values['due_date']:
        day(values['due_date'])
    conn.execute('UPDATE commerce_todos SET status=?,assignee=?,due_date=?,note=?,updated_at=? WHERE id=?',
                 (values['status'], values['assignee'], values['due_date'], values['note'], now_iso(), todo_id))
    event(conn, todo_id, actor, 'updated', {'before': {k: old[k] for k in values}, 'after': values})
    return todo_dict(conn.execute('SELECT * FROM commerce_todos WHERE id=?', (todo_id,)).fetchone())
