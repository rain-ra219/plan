from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta

from app.database import now_iso, to_json, from_json
from .service import new_id
from .taobao import CommerceError, money

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
FIELDS = {
    'catalog': {
        'external_sku': ('平台SKU编码', True), 'sku': ('内部SKU编码', True), 'title': ('商品名称', True),
        'lead_days': ('采购交期天数', True), 'safety_days': ('安全库存天数', True),
    },
    'orders': {
        'order_id': ('订单编号', True), 'line_id': ('订单明细编号', True), 'external_sku': ('平台SKU编码', True),
        'order_date': ('下单日期', True), 'quantity': ('购买数量', True), 'status': ('订单状态', True),
        'refunded_qty': ('已退款件数', False), 'paid_amount': ('明细实付金额', False),
    },
    'stock': {
        'external_sku': ('平台SKU编码', True), 'available_qty': ('可用库存', True),
        'incoming_qty': ('未入库在途数量', False), 'incoming_date': ('预计到货日期', False),
    },
}
STATUS_MAP = {key: key for key in ('paid', 'shipped', 'completed', 'cancelled', 'unpaid')}
STATUS_MAP.update({'待发货': 'paid', '已付款': 'paid', '已发货': 'shipped', '待收货': 'shipped',
                   '交易完成': 'completed', '已完成': 'completed', '已取消': 'cancelled',
                   '交易关闭': 'cancelled', '待付款': 'unpaid'})


def source(conn, source_id):
    row = conn.execute('SELECT * FROM commerce_sources WHERE id=?', (source_id,)).fetchone()
    if not row:
        raise CommerceError('数据来源不存在')
    return dict(row)


def fields_for(kind):
    if kind not in FIELDS:
        raise CommerceError('请选择商品、订单或库存报表')
    return FIELDS[kind]


def read_csv(raw, *, allow_empty=False):
    if len(raw) > MAX_BYTES:
        raise CommerceError('CSV 文件不能超过2MB')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeError:
        try:
            text = raw.decode('gb18030')
        except UnicodeError:
            raise CommerceError('请另存为 UTF-8 CSV 后导入') from None
    if '\x00' in text:
        raise CommerceError('不支持二进制文件，请另存为 CSV')
    try:
        rows = list(csv.reader(io.StringIO(text), strict=True))
    except csv.Error:
        raise CommerceError('CSV 格式错误，请检查引号和列分隔符') from None
    if not rows or not rows[0] or len(rows[0]) > 80 or len(rows) > MAX_ROWS + 1:
        raise CommerceError('文件需要表头，最多80列、5000条明细')
    headers = [v.strip() for v in rows[0]]
    if any(not h or len(h) > 100 for h in headers) or len(set(headers)) != len(headers):
        raise CommerceError('表头不能为空、重复或超过100个字符')
    data = []
    for number, values in enumerate(rows[1:], 2):
        if not values or not any(v.strip() for v in values):
            continue
        if len(values) != len(headers) or any(len(v) > 4000 for v in values):
            raise CommerceError(f'第{number}行列数不一致或字段过长')
        data.append((number, dict(zip(headers, values))))
    if not data and not allow_empty:
        raise CommerceError('文件没有数据明细')
    return headers, data


def inspect_csv(raw, kind):
    fields = fields_for(kind)
    headers, data = read_csv(raw, allow_empty=kind == 'orders')
    return {'headers': headers, 'row_count': len(data),
            'fields': [{'key': key, 'label': label, 'required': required} for key, (label, required) in fields.items()],
            'suggested_mapping': {key: next((h for h in headers if h in {key, label}), '') for key, (label, _) in fields.items()}}


def text_field(value, maximum=100):
    value = str(value).strip()
    if not value or len(value) > maximum or re.search(r'[\x00-\x1f]', value):
        raise CommerceError(f'不能为空或超过{maximum}字符')
    return value


def number(value, *, maximum=1000000):
    value = str(value).strip()
    if not re.fullmatch(r'\d{1,9}', value) or int(value) > maximum:
        raise CommerceError(f'需要0至{maximum}的整数')
    return int(value)


def day(value):
    try:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError()
        result = date.fromisoformat(value)
        if result.year < 1970:
            raise ValueError()
        return result
    except (TypeError, ValueError):
        raise CommerceError('日期需为1970年之后的 YYYY-MM-DD，如 2026-10-14') from None


def normalize(kind, values):
    result = {}
    for key, (label, required) in fields_for(kind).items():
        value = values.get(key, '').strip()
        if not value and not required:
            result[key] = 0 if key in {'refunded_qty', 'incoming_qty'} else None
            continue
        try:
            if key in {'lead_days', 'safety_days'}:
                result[key] = number(value, maximum=365)
            elif key in {'quantity', 'refunded_qty', 'available_qty', 'incoming_qty'}:
                result[key] = number(value)
                if key == 'quantity' and result[key] == 0:
                    raise CommerceError('购买数量应大于0')
            elif key in {'order_date', 'incoming_date'}:
                result[key] = day(value).isoformat()
            elif key == 'paid_amount':
                result[key] = money(value)
            elif key == 'status':
                if value not in STATUS_MAP:
                    raise CommerceError('仅支持 paid/shipped/completed/cancelled/unpaid 或模板说明中的状态')
                result[key] = STATUS_MAP[value]
            else:
                result[key] = text_field(value, 200 if key == 'title' else 100)
        except CommerceError as exc:
            raise CommerceError(f'{label}：{exc}') from None
    if kind == 'orders' and result['refunded_qty'] > result['quantity']:
        raise CommerceError('已退款件数不能超过购买数量')
    if kind == 'stock' and result['incoming_qty'] and not result['incoming_date']:
        raise CommerceError('在途数量大于0时需要预计到货日期')
    return result


def record_key(kind, row):
    return to_json([row['order_id'], row['line_id']]) if kind == 'orders' else row['external_sku']


def metadata_for(kind, meta):
    if not isinstance(meta, dict):
        raise CommerceError('导入说明格式无效')
    if kind == 'orders':
        start, end = day(meta.get('period_start', '')), day(meta.get('period_end', ''))
        if end < start or (end - start).days > 366 or end > day(now_iso()[:10]):
            raise CommerceError('订单统计期间需为过去的有效日期，且不超过一年')
        return {'period_start': start.isoformat(), 'period_end': end.isoformat(), 'complete_period': meta.get('complete_period') is True}
    if kind == 'stock':
        snapshot = day(meta.get('as_of', ''))
        if snapshot > day(now_iso()[:10]):
            raise CommerceError('库存日期不能晚于今天')
        if meta.get('available_confirmed') is not True:
            raise CommerceError('请确认库存字段为扣除占用后的可用数量，且每个SKU已汇总为一行')
        return {'as_of': snapshot.isoformat(), 'available_confirmed': True}
    return {}


def preview(conn, source_id, kind, raw, mapping, meta, filename, user_id):
    source(conn, source_id)
    fields = fields_for(kind)
    headers, data = read_csv(raw, allow_empty=kind == 'orders')
    if not isinstance(mapping, dict) or set(mapping) - set(fields) or any(not isinstance(v, str) for v in mapping.values()):
        raise CommerceError('列映射格式无效')
    mapped = [v for v in mapping.values() if v]
    if len(set(mapped)) != len(mapped) or any(v not in headers for v in mapped):
        raise CommerceError('列映射重复或包含不存在的表头')
    if any(required and not mapping.get(key) for key, (_, required) in fields.items()):
        raise CommerceError('请完成必填字段的列映射')
    metadata = metadata_for(kind, meta)
    if not data and (not metadata.get('complete_period') or any(
            metadata['period_start'] <= r['order_date'] <= metadata['period_end']
            for r in current_records(conn, source_id, 'orders'))):
        raise CommerceError('仅含表头的订单表只能声明没有已有订单的完整零订单期间；已有订单请更新状态或撤销批次')
    rows, errors, keys = [], [], set()
    for line, original in data:
        try:
            row = normalize(kind, {key: original.get(column, '') for key, column in mapping.items()})
            key = record_key(kind, row)
            if key in keys:
                raise CommerceError('同一文件包含重复SKU或订单明细编号')
            if kind == 'orders' and not metadata['period_start'] <= row['order_date'] <= metadata['period_end']:
                raise CommerceError('订单日期不在本次声明的统计期间内')
            if kind == 'stock' and row['incoming_qty'] and row['incoming_date'] < metadata['as_of']:
                raise CommerceError('在途日期早于库存快照，请先核对是否已到货')
            keys.add(key)
            rows.append(row)
        except CommerceError as exc:
            errors.append({'line': line, 'message': str(exc)})
    result = {'valid': not errors, 'row_count': len(data), 'preview': rows[:20], 'errors': errors[:50],
              'error_count': len(errors), 'ignored_columns': [h for h in headers if h not in mapped],
              'metadata': metadata, 'batch_id': None}
    if errors:
        return result
    current, batch_id = now_iso(), new_id('import')
    conn.execute("UPDATE commerce_imports SET status='expired',payload_json='[]' WHERE status='preview' AND expires_at<?", (current,))
    if conn.execute("SELECT count(*) FROM commerce_imports WHERE status='preview' AND created_by=?", (user_id,)).fetchone()[0] >= 20:
        raise CommerceError('待确认的预览已达20批，请先确认或等待过期')
    # Only normalized business fields are stored. Raw uploads and ignored columns are discarded.
    safe_name = re.split(r'[/\\]', filename or 'report.csv')[-1][:150]
    conn.execute('''INSERT INTO commerce_imports
        (id,source_id,kind,filename,status,row_count,payload_json,metadata_json,created_by,created_at,expires_at)
        VALUES (?,?,?,?,'preview',?,?,?,?,?,?)''', (batch_id, source_id, kind, safe_name, len(rows), to_json(rows),
        to_json(metadata), user_id, current, (datetime.fromisoformat(current) + timedelta(minutes=30)).isoformat()))
    result['batch_id'] = batch_id
    return result


def current_records(conn, source_id, kind):
    rows = conn.execute('''SELECT r.data_json,b.id AS batch_id,b.metadata_json,b.committed_at FROM commerce_import_records r
        JOIN commerce_imports b ON b.id=r.batch_id WHERE b.source_id=? AND b.kind=? AND b.status='committed'
        ORDER BY b.commit_seq''', (source_id, kind)).fetchall()
    if kind == 'stock' and rows:
        latest = rows[-1]['batch_id']
        rows = [r for r in rows if r['batch_id'] == latest]
    merged = {}
    for row in rows:
        data = from_json(row['data_json'], {})
        merged[record_key(kind, data)] = {**data, '_batch_id': row['batch_id']}
    return list(merged.values())


def commit(conn, batch_id, user_id):
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute('SELECT * FROM commerce_imports WHERE id=? AND created_by=?', (batch_id, user_id)).fetchone()
    if not row:
        raise CommerceError('导入预览不存在或不属于当前用户')
    if row['status'] == 'committed':
        return {'id': batch_id, 'status': 'committed', 'row_count': row['row_count'], 'already_committed': True}
    if row['status'] != 'preview' or row['expires_at'] < now_iso():
        raise CommerceError('预览已过期或已撤销，请重新上传')
    records = from_json(row['payload_json'], [])
    existing = {record_key(row['kind'], r) for r in current_records(conn, row['source_id'], row['kind'])}
    capacity = len({record_key(row['kind'], r) for r in records} | (existing if row['kind'] != 'stock' else set()))
    if capacity > (50000 if row['kind'] == 'orders' else 5000):
        raise CommerceError('当前来源超过容量：订单50000条、商品和库存各5000条，请缩小导入范围')
    if conn.execute('SELECT count(*) FROM commerce_import_records r JOIN commerce_imports b ON b.id=r.batch_id WHERE b.source_id=?',
                    (row['source_id'],)).fetchone()[0] + len(records) > 300000:
        raise CommerceError('该来源历史版本已达300000行，请先备份并新建来源归档')
    meta = from_json(row['metadata_json'], {})
    if row['kind'] == 'orders' and not records and any(meta['period_start'] <= r['order_date'] <= meta['period_end']
            for r in current_records(conn, row['source_id'], 'orders')):
        raise CommerceError('期间已出现订单，零订单声明失效，请重新导出核对')
    seq = conn.execute('SELECT COALESCE(MAX(commit_seq),0)+1 FROM commerce_imports').fetchone()[0]
    conn.executemany('INSERT INTO commerce_import_records VALUES (?,?,?)',
                     [(batch_id, record_key(row['kind'], r), to_json(r)) for r in records])
    conn.execute("UPDATE commerce_imports SET status='committed',payload_json='[]',committed_at=?,commit_seq=? WHERE id=?", (now_iso(), seq, batch_id))
    return {'id': batch_id, 'status': 'committed', 'row_count': len(records), 'already_committed': False}


def revert(conn, batch_id, actor=''):
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute('SELECT * FROM commerce_imports WHERE id=?', (batch_id,)).fetchone()
    if not row or row['status'] != 'committed':
        raise CommerceError('此批次不是已生效的导入')
    latest = conn.execute("SELECT id FROM commerce_imports WHERE source_id=? AND kind=? AND status='committed' ORDER BY commit_seq DESC LIMIT 1",
                          (row['source_id'], row['kind'])).fetchone()
    if latest['id'] != batch_id:
        raise CommerceError('请从该来源、该报表类型的最后一批开始撤销，避免覆盖后续修正')
    conn.execute("UPDATE commerce_imports SET status='reverted',reverted_at=?,reverted_by=? WHERE id=?", (now_iso(), actor, batch_id))
    return {'id': batch_id, 'status': 'reverted'}


def template(kind):
    fields = fields_for(kind)
    stream = io.StringIO(newline='')
    csv.writer(stream).writerow([label for label, _ in fields.values()])
    return '\ufeff' + stream.getvalue()
