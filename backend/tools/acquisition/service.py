from __future__ import annotations

import hashlib
import csv
import io
import json
import re
import sqlite3
import uuid
from datetime import date, datetime, timedelta

from app.database import BEIJING_TZ, now_iso
from tools.lead_import.workflow import normalize_row
from tools.personal_shop.service import clean_url, money_text


class ConflictError(ValueError):
    pass


DEFAULT_STATE = dict(owner='', next_followup_at=None, source_content_id=None,
                     source_confirmation='unknown', source_note='', summary='', priority='unknown',
                     validity='pending', valid_reason='', outcome='open', outcome_note='',
                     deal_reference='', order_id=None, revision=0)
CONTENT_FIELDS = ('title', 'body', 'target_customer', 'product', 'platform', 'topic')


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def timestamp(value, *, allow_future=True):
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError
        parsed = parsed.astimezone(BEIJING_TZ)
        if not allow_future and parsed > datetime.now(BEIJING_TZ) + timedelta(minutes=5):
            raise ValueError
        return parsed.isoformat(timespec='seconds')
    except (ValueError, AttributeError, OverflowError):
        raise ValueError('时间须为带时区的 ISO 日期时间，已发生事件不能晚于当前时间。') from None


def get_content(conn, cid):
    row = conn.execute('SELECT * FROM acquisition_contents WHERE id=?', (cid,)).fetchone()
    if row is None:
        raise LookupError('内容记录不存在。')
    return dict(row)


def checked_draft(conn, did):
    row = conn.execute('''SELECT d.*,p.name AS product_name FROM personal_shop_drafts d
                          JOIN personal_shop_products p ON p.id=d.product_id WHERE d.id=?''', (did,)).fetchone()
    if row is None:
        raise LookupError('个人店草稿不存在。')
    if row['stale'] or row['status'] not in ('approved', 'published'):
        raise ConflictError('仅能复用已审核且未过期的个人店草稿。')
    return dict(row)


def create_content(conn, values):
    if conn.execute('SELECT count(*) FROM acquisition_contents').fetchone()[0] >= 2000:
        raise ConflictError('内容记录已达本地上限 2000 条，请先整理。')
    values = dict(values)
    did = values.get('source_draft_id')
    if did:
        draft = checked_draft(conn, did)
        values['title'] = values.get('title') or draft['title']
        values['body'] = values.get('body') or draft['body']
        values['product'] = values.get('product') or draft['product_name']
    if not values.get('title') or not values.get('body'):
        raise ValueError('请填写标题和正文，或选择可复用的已审核草稿。')
    current = now_iso()
    item = {k: values.get(k, '') for k in CONTENT_FIELDS}
    item.update(id=uuid.uuid4().hex, source_draft_id=did, created_at=current, updated_at=current)
    keys = list(item)
    conn.execute(f"INSERT INTO acquisition_contents ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",
                 tuple(item[k] for k in keys))
    return get_content(conn, item['id'])


def update_content(conn, cid, values):
    old = get_content(conn, cid)
    if values['revision'] != old['revision']:
        raise ConflictError('内容已更新，请刷新后重试。')
    changes = {k: v for k, v in values.items() if k != 'revision' and v != old[k]}
    if not changes:
        return old
    if old['status'] == 'published':
        raise ConflictError('已发布内容保留历史事实；如需改版，请新建内容记录。')
    edited = any(k in CONTENT_FIELDS for k in changes)
    new_status = changes.get('status', old['status'])
    if edited:
        if new_status == 'published':
            raise ConflictError('修改内容后需要先保存并重新审核，再登记发布。')
        new_status = 'draft'
    if new_status in ('reviewed', 'published'):
        if old['source_draft_id']:
            checked_draft(conn, old['source_draft_id'])
        if not all((changes.get(k, old[k]) or '').strip() for k in ('title', 'body', 'target_customer', 'product', 'platform')):
            raise ValueError('审核前请补齐标题、正文、目标客户、产品和平台。')
    if new_status == 'published':
        if old['status'] != 'reviewed':
            raise ConflictError('内容须先审核，再登记人工发布。')
        url = clean_url(changes.get('published_url', old['published_url']))
        if not url:
            raise ValueError('登记发布须提供实际的公网 HTTPS 内容链接。')
        duplicate = conn.execute('SELECT id FROM acquisition_contents WHERE published_url=? AND id<>?', (url, cid)).fetchone()
        if duplicate:
            raise ConflictError('该发布链接已登记，请复用已有内容。')
        changes['published_url'] = url
    elif changes.get('published_url'):
        raise ValueError('请在登记发布时填写实际链接。')
    changes.update(status=new_status, updated_at=now_iso())
    keys = list(changes)
    conn.execute(f"UPDATE acquisition_contents SET {','.join(k+'=?' for k in keys)},revision=revision+1 WHERE id=?",
                 (*[changes[k] for k in keys], cid))
    return get_content(conn, cid)


def get_lead(conn, lid, *, history=True):
    row = conn.execute('SELECT * FROM leads WHERE id=?', (lid,)).fetchone()
    if row is None:
        raise LookupError('线索不存在。')
    result = dict(row)
    state = conn.execute('SELECT * FROM acquisition_lead_state WHERE lead_id=?', (lid,)).fetchone()
    result.update(dict(state) if state else DEFAULT_STATE)
    result['lead_id'] = lid
    content_id = result.get('source_content_id')
    result['source_content_title'] = get_content(conn, content_id)['title'] if content_id else ''
    result['is_overdue'] = bool(result['outcome'] == 'open' and result['next_followup_at'] and result['next_followup_at'] < now_iso())
    order = conn.execute('SELECT * FROM personal_shop_orders WHERE id=?', (result['order_id'],)).fetchone() if result['order_id'] else None
    result['order_requires_review'] = bool(result['outcome'] == 'won' and result['order_id'] and
                                          (order is None or order['status'] not in ('shipped', 'completed') or
                                           order['paid_amount'] <= order['refund_amount']))
    if history:
        # Histories are append-only; bounds keep individual detail responses predictable.
        result['followups'] = [dict(r) for r in conn.execute(
            'SELECT * FROM acquisition_followups WHERE lead_id=? ORDER BY occurred_at DESC,id DESC LIMIT 200', (lid,))]
        result['analyses'] = [dict(id=r['id'], lead_id=lid, input_hash=r['input_hash'], actor=r['actor'],
                                   created_at=r['created_at'], **json.loads(r['result_json'])) for r in conn.execute(
            'SELECT * FROM acquisition_analyses WHERE lead_id=? ORDER BY created_at DESC,rowid DESC LIMIT 30', (lid,))]
        result['audit'] = [dict(id=r['id'], changes=json.loads(r['changes_json']), actor=r['actor'], created_at=r['created_at'])
                           for r in conn.execute('SELECT * FROM acquisition_audit WHERE lead_id=? ORDER BY rowid DESC LIMIT 100', (lid,))]
    return result


def ensure_state(conn, lid):
    conn.execute('INSERT OR IGNORE INTO acquisition_lead_state(lead_id,updated_at) VALUES (?,?)', (lid, now_iso()))


def validate_state(conn, value):
    cid = value['source_content_id']
    confirmation = value['source_confirmation']
    if confirmation == 'unknown' and cid:
        raise ValueError('来源未知时不能分配内容，请选择待确认或已确认。')
    if confirmation != 'unknown' and not cid:
        raise ValueError('待确认或已确认来源须选择内容记录。')
    if cid:
        content = get_content(conn, cid)
        if content['status'] != 'published':
            raise ValueError('仅能将已发布内容关联为咨询来源。')
    if confirmation == 'confirmed' and not value['source_note']:
        raise ValueError('请填写来源确认依据；不能根据客户描述自动推测来源。')
    if value['validity'] != 'pending' and not value['valid_reason']:
        raise ValueError('确认有效或无效线索时须说明依据。')
    if value['next_followup_at'] and not value['owner']:
        raise ValueError('设置下次跟进时间前，请先指定负责人。')
    if value['outcome'] == 'won':
        if value['validity'] != 'valid' or not value['outcome_note'] or not (value['deal_reference'] or value['order_id']):
            raise ValueError('登记成交须确认有效、填写成交依据，并提供唯一成交编号或个人店订单。')
    if value['outcome'] == 'lost' and not value['outcome_note']:
        raise ValueError('请记录未成交原因。')
    if value['outcome'] != 'won' and (value['order_id'] or value['deal_reference']):
        raise ValueError('成交编号和订单仅用于已成交线索。')
    if value['outcome'] != 'open' and value['next_followup_at']:
        raise ValueError('结束跟进时请清空下一次跟进时间。')
    if value['order_id']:
        row = conn.execute('SELECT * FROM personal_shop_orders WHERE id=?', (value['order_id'],)).fetchone()
        if row is None:
            raise LookupError('关联订单不存在。')
        if row['status'] in ('cancelled', 'refunded', 'pending') or row['paid_amount'] <= row['refund_amount']:
            raise ValueError('关联成交须选择已付款且未全额退款的订单。')
        # Canonical order number prevents registering the same order again as a manual reference.
        if value['deal_reference'] and value['deal_reference'].casefold() != row['order_no'].casefold():
            raise ValueError('关联订单时，成交编号须与订单号一致或留空。')
        value['deal_reference'] = row['order_no']
    elif value['deal_reference']:
        existing_order = conn.execute('SELECT id FROM personal_shop_orders WHERE order_no=? COLLATE NOCASE', (value['deal_reference'],)).fetchone()
        if existing_order:
            raise ValueError('该编号已属于个人店订单，请选择对应订单进行关联。')


def audit(conn, lid, changes, actor):
    conn.execute('INSERT INTO acquisition_audit VALUES (?,?,?,?,?)',
                 (uuid.uuid4().hex, lid, json.dumps(changes, ensure_ascii=False), actor, now_iso()))


def update_lead(conn, lid, values, actor):
    old = get_lead(conn, lid, history=False)
    if values['revision'] != old['revision']:
        raise ConflictError('线索已更新，请刷新后重试。')
    merged = {k: old[k] for k in DEFAULT_STATE}
    merged.update({k: v for k, v in values.items() if k != 'revision'})
    if 'next_followup_at' in values:
        merged['next_followup_at'] = timestamp(values['next_followup_at'])
    validate_state(conn, merged)
    changes = {k: v for k, v in merged.items() if k != 'revision' and v != old[k]}
    if not changes:
        return get_lead(conn, lid)
    ensure_state(conn, lid)
    keys = list(changes)
    try:
        conn.execute(f"UPDATE acquisition_lead_state SET {','.join(k+'=?' for k in keys)},revision=revision+1,updated_at=? WHERE lead_id=?",
                     (*[changes[k] for k in keys], now_iso(), lid))
    except sqlite3.IntegrityError:
        raise ConflictError('该成交编号或订单已归属另一条线索，不能重复归因。') from None
    audit(conn, lid, {k: {'before': old[k], 'after': v} for k, v in changes.items()}, actor)
    return get_lead(conn, lid)


def create_inquiry(conn, values, actor):
    values = dict(values)
    values['inquiry_time'] = timestamp(values['inquiry_time'], allow_future=False)
    request_id = values.pop('request_id')
    payload_hash = digest(values)
    previous = conn.execute('SELECT * FROM acquisition_inquiry_requests WHERE request_id=?', (request_id,)).fetchone()
    if previous:
        if previous['payload_hash'] != payload_hash:
            raise ConflictError('提交编号已用于不同内容，请刷新后重试。')
        return dict(get_lead(conn, previous['lead_id']), duplicate=True)
    lead = normalize_row({k: values[k] for k in ('source_platform', 'inquiry_time', 'customer_name', 'product_title', 'raw_content')})
    existing = conn.execute('SELECT id FROM leads WHERE lead_key=?', (lead['lead_key'],)).fetchone()
    lid = existing['id'] if existing else lead['id']
    if not existing:
        keys = list(lead)
        current = now_iso()
        conn.execute(f"INSERT INTO leads ({','.join(keys)},created_at,updated_at) VALUES ({','.join('?' for _ in keys)},?,?)",
                     (*[lead[k] for k in keys], current, current))
        # Customer grouping follows the existing import identity rule, without invoking a workflow or remote sync.
        conn.execute('''INSERT OR IGNORE INTO customers(id,customer_name,contact_person,region,contact,source_platform,
                        created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)''',
                     (lead['customer_id'], lead['customer_name'], '', '', '', lead['source_platform'], current, current))
        conn.execute('''UPDATE customers SET lead_count=(SELECT count(*) FROM leads WHERE customer_id=?),
                        pending_count=(SELECT count(*) FROM leads WHERE customer_id=? AND status NOT IN ('已成交','无效','已关闭')),
                        latest_inquiry_time=?,latest_raw_content=?,updated_at=? WHERE id=?''',
                     (lead['customer_id'], lead['customer_id'], lead['inquiry_time'], lead['raw_content'], current, lead['customer_id']))
        update_lead(conn, lid, dict(revision=0, source_content_id=values.get('source_content_id'),
                                   source_confirmation=values.get('source_confirmation', 'unknown'),
                                   source_note=values.get('source_note', '')), actor)
    # Duplicate observations never overwrite a person's attribution or follow-up edits.
    conn.execute('INSERT INTO acquisition_inquiry_requests VALUES (?,?,?,?)', (request_id, payload_hash, lid, now_iso()))
    return dict(get_lead(conn, lid), duplicate=bool(existing))


def add_followup(conn, lid, values, actor):
    old = get_lead(conn, lid, history=False)
    if old['revision'] != values['revision']:
        raise ConflictError('线索已更新，请刷新后重试。')
    if old['outcome'] != 'open':
        raise ConflictError('请先重新打开线索，再添加跟进。')
    if not old['owner']:
        raise ValueError('请先分配负责人。')
    occurred_at = timestamp(values.get('occurred_at') or now_iso(), allow_future=False)
    next_at = timestamp(values.get('next_followup_at', old['next_followup_at']))
    ensure_state(conn, lid)
    conn.execute('INSERT INTO acquisition_followups VALUES (?,?,?,?,?,?,?)',
                 (uuid.uuid4().hex, lid, values['note'], occurred_at, next_at, actor, now_iso()))
    conn.execute('UPDATE acquisition_lead_state SET next_followup_at=?,revision=revision+1,updated_at=? WHERE lead_id=?',
                 (next_at, now_iso(), lid))
    return get_lead(conn, lid)


def snapshot(lead):
    return {k: lead.get(k, '') for k in ('raw_content', 'product_title', 'source_platform', 'inquiry_time')}


def save_analysis(conn, lid, expected_revision, expected_input, result, actor):
    current = get_lead(conn, lid, history=False)
    if current['revision'] != expected_revision or snapshot(current) != expected_input:
        raise ConflictError('分析期间线索已变化，建议未保存，请刷新后重新分析。')
    ensure_state(conn, lid)
    conn.execute('INSERT INTO acquisition_analyses VALUES (?,?,?,?,?,?)',
                 (uuid.uuid4().hex, lid, digest(expected_input), json.dumps(result, ensure_ascii=False), actor, now_iso()))
    conn.execute('UPDATE acquisition_lead_state SET revision=revision+1,updated_at=? WHERE lead_id=?', (now_iso(), lid))
    return get_lead(conn, lid)


def inquiry_local_day(value):
    """Legacy CSV timestamps have no offset and represent Shanghai local time.

    Invalid or absent inquiry timestamps remain visible without a date filter;
    they never borrow the lead creation date to guess an attribution cohort.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except (ValueError, OverflowError):
        parsed = None
        for pattern in ('%Y/%m/%d %H:%M:%S', '%Y/%m/%d %H:%M', '%Y/%m/%d'):
            try:
                parsed = datetime.strptime(text, pattern)
                break
            except (ValueError, OverflowError):
                continue
        if parsed is None:
            return None
    try:
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=BEIJING_TZ)
        return parsed.astimezone(BEIJING_TZ).date().isoformat()
    except (ValueError, OverflowError):
        return None


def cohort_scope(*, date_from=None, date_to=None, source_platform=''):
    for value in (date_from, date_to):
        if value is None:
            continue
        try:
            if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
                raise ValueError
            date.fromisoformat(value)
        except ValueError:
            raise ValueError('日期须为有效的 YYYY-MM-DD。') from None
    if date_from and date_to and date_from > date_to:
        raise ValueError('开始日期不能晚于结束日期。')
    return dict(date_from=date_from, date_to=date_to, source_platform=source_platform,
                timezone='Asia/Shanghai', basis='inquiry_time')


def filter_clause(conn, *, q='', stage='all', validity='all', priority='all', owner='',
                  date_from=None, date_to=None, source_platform=''):
    """One predicate shared by queue, overview cohort and CSV export."""
    scope = cohort_scope(date_from=date_from, date_to=date_to, source_platform=source_platform)
    where, args = [], []
    if date_from or date_to:
        if not getattr(conn, 'postgres', False):
            conn.create_function('acquisition_local_day', 1, inquiry_local_day, deterministic=True)
        if date_from:
            where.append('acquisition_local_day(l.inquiry_time)>=?')
            args.append(date_from)
        if date_to:
            where.append('acquisition_local_day(l.inquiry_time)<=?')
            args.append(date_to)
    if source_platform:
        where.append('l.source_platform=?')
        args.append(source_platform)
    if owner:
        where.append("COALESCE(s.owner,'')=?")
        args.append(owner)
    if q:
        where.append("(l.customer_name LIKE ? ESCAPE '\\' OR l.raw_content LIKE ? ESCAPE '\\' OR l.product_title LIKE ? ESCAPE '\\')")
        pattern = '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        args.extend([pattern] * 3)
    if stage in ('overdue', 'today', 'unassigned', 'unscheduled'):
        where.append("COALESCE(s.outcome,'open')='open'")
        if stage == 'overdue':
            where.append('s.next_followup_at<?')
            args.append(now_iso())
        elif stage == 'today':
            start, end = today_bounds()
            where.append('s.next_followup_at>=? AND s.next_followup_at<?')
            args.extend([start, end])
        elif stage == 'unassigned':
            where.append("COALESCE(s.owner,'')=''")
        elif stage == 'unscheduled':
            where.append("COALESCE(s.next_followup_at,'')=''")
    elif stage != 'all':
        where.append("COALESCE(s.outcome,'open')=?")
        args.append(stage)
    if validity != 'all':
        where.append("COALESCE(s.validity,'pending')=?")
        args.append(validity)
    if priority != 'all':
        where.append("COALESCE(s.priority,'unknown')=?")
        args.append(priority)
    return (' WHERE ' + ' AND '.join(where) if where else ''), args, scope


def today_bounds():
    current = datetime.fromisoformat(now_iso()).astimezone(BEIJING_TZ)
    start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.isoformat(timespec='seconds'), (start + timedelta(days=1)).isoformat(timespec='seconds')


def queue_order(stage):
    # Scheduled items first and oldest due time first. Missing schedules have no
    # fabricated due date and retain the ordinary latest-update ordering.
    if stage in ('overdue', 'today', 'unassigned'):
        return " ORDER BY CASE WHEN COALESCE(s.next_followup_at,'')='' THEN 1 ELSE 0 END,s.next_followup_at ASC,l.id DESC"
    return ' ORDER BY COALESCE(s.updated_at,l.updated_at) DESC,l.id DESC'


def list_leads(conn, *, offset=0, limit=25, q='', stage='all', validity='all', priority='all', owner='',
               date_from=None, date_to=None, source_platform=''):
    condition, args, _ = filter_clause(conn, q=q, stage=stage, validity=validity, priority=priority, owner=owner,
                                      date_from=date_from, date_to=date_to, source_platform=source_platform)
    base = ' FROM leads l LEFT JOIN acquisition_lead_state s ON s.lead_id=l.id' + condition
    total = conn.execute('SELECT count(*)' + base, args).fetchone()[0]
    rows = conn.execute('SELECT l.id' + base + queue_order(stage) + ' LIMIT ? OFFSET ?',
                        (*args, limit, offset)).fetchall()
    return dict(items=[get_lead(conn, r['id'], history=False) for r in rows], total=total,
                offset=offset, limit=limit, has_more=offset+limit < total)


def overview(conn, *, date_from=None, date_to=None, source_platform=''):
    # Retain the original human outcome in history, but exclude subsequently voided
    # orders from current conversion counts and explicitly surface them for review.
    valid_won = "s.outcome='won' AND (s.order_id IS NULL OR (o.status IN ('shipped','completed') AND o.paid_amount>o.refund_amount))"
    condition, cohort_args, scope = filter_clause(conn, date_from=date_from, date_to=date_to, source_platform=source_platform)
    today_start, tomorrow_start = today_bounds()
    aggregate = conn.execute(f'''SELECT count(*) AS leads_total,
        count(*) FILTER (WHERE s.validity='valid') AS valid_total,
        count(*) FILTER (WHERE COALESCE(s.validity,'pending')='pending') AS pending_total,
        count(*) FILTER (WHERE {valid_won}) AS won_total,
        count(*) FILTER (WHERE ({valid_won}) AND s.source_confirmation='confirmed') AS confirmed_source_won,
        count(*) FILTER (WHERE ({valid_won}) AND s.source_confirmation<>'confirmed') AS unknown_source_won,
        count(*) FILTER (WHERE s.outcome='won' AND s.order_id IS NOT NULL AND
            (o.id IS NULL OR o.status NOT IN ('shipped','completed') OR o.paid_amount<=o.refund_amount)) AS order_review_total,
        count(*) FILTER (WHERE COALESCE(s.outcome,'open')='open' AND s.next_followup_at<?) AS overdue_count,
        count(*) FILTER (WHERE COALESCE(s.outcome,'open')='open' AND s.next_followup_at>=? AND s.next_followup_at<?) AS today_count,
        count(*) FILTER (WHERE COALESCE(s.outcome,'open')='open' AND COALESCE(s.owner,'')='') AS unassigned_count,
        count(*) FILTER (WHERE COALESCE(s.outcome,'open')='open' AND COALESCE(s.next_followup_at,'')='') AS unscheduled_count
        FROM leads l LEFT JOIN acquisition_lead_state s ON s.lead_id=l.id
        LEFT JOIN personal_shop_orders o ON o.id=s.order_id{condition}''',
        (now_iso(), today_start, tomorrow_start, *cohort_args)).fetchone()
    metrics = dict(aggregate)
    metrics['valid_rate'] = round(metrics['valid_total']/metrics['leads_total'], 4) if metrics['leads_total'] else None
    metrics['contents_total'] = conn.execute('SELECT count(*) FROM acquisition_contents').fetchone()[0]
    metrics['published_total'] = conn.execute("SELECT count(*) FROM acquisition_contents WHERE status='published'").fetchone()[0]
    # Aggregate only matching inquiries, then left-join against all content
    # archives so a zero-result filter does not hide selectable content.
    attribution_where = condition + (" AND " if condition else " WHERE ") + "s.source_confirmation='confirmed'"
    attributed = {r['source_content_id']: dict(r) for r in conn.execute(f'''SELECT s.source_content_id,
        count(*) AS leads_count, count(*) FILTER (WHERE s.validity='valid') AS valid_count,
        count(*) FILTER (WHERE {valid_won}) AS won_count FROM leads l
        JOIN acquisition_lead_state s ON s.lead_id=l.id
        LEFT JOIN personal_shop_orders o ON o.id=s.order_id{attribution_where}
        GROUP BY s.source_content_id''', cohort_args)}
    contents = []
    for row in conn.execute('SELECT * FROM acquisition_contents ORDER BY updated_at DESC,id DESC LIMIT 2000'):
        item = dict(row)
        counts = attributed.get(item['id'], {})
        item.update({key: counts.get(key, 0) for key in ('leads_count', 'valid_count', 'won_count')})
        contents.append(item)
    drafts = [dict(r) for r in conn.execute('''SELECT d.id,d.title,d.body,d.status,d.published_url,d.product_id,p.name AS product_name
        FROM personal_shop_drafts d JOIN personal_shop_products p ON p.id=d.product_id
        WHERE d.status IN ('approved','published') AND d.stale=0 ORDER BY d.updated_at DESC LIMIT 200''')]
    orders = []
    for row in conn.execute('''SELECT o.id,o.order_no,o.product_id,p.name AS product_name,o.paid_amount,o.refund_amount,o.status,o.ordered_on
        FROM personal_shop_orders o JOIN personal_shop_products p ON p.id=o.product_id
        WHERE o.status NOT IN ('cancelled','refunded','pending') AND o.paid_amount>o.refund_amount
        ORDER BY o.ordered_on DESC,o.id DESC LIMIT 500'''):
        order = dict(row)
        order['paid_amount'], order['refund_amount'] = money_text(order['paid_amount']), money_text(order['refund_amount'])
        orders.append(order)
    platforms = [r[0] for r in conn.execute("SELECT DISTINCT source_platform FROM leads WHERE COALESCE(source_platform,'')<>'' ORDER BY source_platform")]
    return dict(metrics=metrics, contents=contents, published_drafts=drafts, orders=orders, platforms=platforms, scope=scope)


EXPORT_FIELDS = (
    ('id', '线索ID'), ('customer_name', '客户名称'), ('source_platform', '来源平台'),
    ('inquiry_time', '咨询时间'), ('product_title', '商品'), ('raw_content', '咨询原文'),
    ('summary', '人工摘要'), ('priority', '优先级'), ('validity', '有效性'),
    ('valid_reason', '有效性依据'), ('owner', '负责人'), ('next_followup_at', '下次跟进时间'),
    ('outcome', '跟进结果'), ('outcome_note', '结果依据'), ('deal_reference', '成交编号'),
    ('order_id', '关联订单ID'), ('source_confirmation', '来源确认状态'),
    ('source_content_id', '来源内容ID'), ('source_content_title', '来源内容标题'),
    ('source_note', '来源依据'), ('order_requires_review', '关联订单待复核'),
)
EXPORT_MAX_ROWS = 10000


def safe_csv_cell(value):
    if value is None:
        return ''
    text = str(value)
    # CSV quoting protects delimiters, not spreadsheet formulas. Preserve the
    # original text after a quote prefix even if it starts with control spaces.
    start = 0
    while start < len(text) and (text[start].isspace() or text[start] in '\ufeff\u200b\x00'):
        start += 1
    leading = text[start:]
    return "'" + text if leading.startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')) else text


def export_leads_csv(conn, *, q='', stage='all', validity='all', priority='all', owner='',
                     date_from=None, date_to=None, source_platform=''):
    condition, args, _ = filter_clause(conn, q=q, stage=stage, validity=validity, priority=priority, owner=owner,
                                      date_from=date_from, date_to=date_to, source_platform=source_platform)
    base = ' FROM leads l LEFT JOIN acquisition_lead_state s ON s.lead_id=l.id' + condition
    rows = conn.execute('SELECT l.id' + base + queue_order(stage) + ' LIMIT ?', (*args, EXPORT_MAX_ROWS + 1)).fetchall()
    if len(rows) > EXPORT_MAX_ROWS:
        raise ValueError('导出最多 10000 条线索，请缩小日期、渠道或跟进筛选范围。')
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow([label for _, label in EXPORT_FIELDS])
    for row in rows:
        lead = get_lead(conn, row['id'], history=False)
        values = []
        for key, _ in EXPORT_FIELDS:
            value = lead.get(key)
            if key == 'order_requires_review':
                value = '是' if value else '否'
            values.append(safe_csv_cell(value))
        writer.writerow(values)
    return ('\ufeff' + output.getvalue()).encode('utf-8')
