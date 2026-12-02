"""TOP read-only adapter. Credentials stay in environment variables, never in reports."""
from __future__ import annotations

import hashlib
import os
import re
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import httpx

GATEWAY = 'https://gw.api.taobao.com/router/rest'
METHODS = {'taobao.items.onsale.get', 'taobao.items.inventory.get', 'taobao.item.skus.get'}
MAX_ITEMS = 2000
PAGE_SIZE = 50


class CommerceError(ValueError):
    pass


def money(value):
    if value is None or value == '':
        return None
    try:
        if len(str(value)) > 64:
            raise InvalidOperation
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0 or amount > Decimal('1000000000') or not -4 <= amount.as_tuple().exponent <= 10:
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        raise CommerceError('价格字段无效') from None
    return format(amount, 'f')


def env_name(value: str) -> str:
    value = value.strip()
    if not re.fullmatch(r'TAOBAO_[A-Z0-9_]{1,70}', value):
        raise CommerceError('请填写 TAOBAO_ 开头的环境变量名称，不要填写密钥本身')
    return value


def credential_state(shop):
    missing = [shop[k] for k in ('app_key_env', 'app_secret_env', 'session_env') if not os.getenv(shop[k], '').strip()]
    return {'configured': not missing, 'missing': missing}


def sign_top(params: dict[str, str], secret: str) -> str:
    content = ''.join(k + str(v) for k, v in sorted(params.items()) if k != 'sign' and v != '')
    return hashlib.md5((secret + content + secret).encode('utf-8')).hexdigest().upper()


class TaobaoClient:
    def __init__(self, shop, *, transport=None):
        if not credential_state(shop)['configured']:
            raise CommerceError('商家授权尚未配置；请先配置应用凭据和店铺授权 Session')
        self.app_key = os.environ[shop['app_key_env']].strip()
        self.secret = os.environ[shop['app_secret_env']].strip()
        self.session = os.environ[shop['session_env']].strip()
        self.transport = transport
        self.last_request = 0.0
        self.deadline = time.monotonic() + 240

    def call(self, method, **business):
        if method not in METHODS:
            raise CommerceError('该连接只允许读取商品和 SKU')
        if time.monotonic() > self.deadline:
            raise CommerceError('同步超过4分钟，原快照保留；请缩小店铺范围或接入增量同步')
        if self.transport is None:
            time.sleep(max(0, .35 - (time.monotonic() - self.last_request)))
        params = {k: str(v) for k, v in business.items()}
        params.update(method=method, app_key=self.app_key, session=self.session, v='2.0', format='json',
                      sign_method='md5', timestamp=datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S'))
        params['sign'] = sign_top(params, self.secret)
        self.last_request = time.monotonic()
        try:
            with httpx.Client(timeout=20, transport=self.transport, follow_redirects=False) as client:
                with client.stream('POST', GATEWAY, data=params) as response:
                    if response.status_code != 200:
                        raise CommerceError(f'淘宝接口 HTTP {response.status_code}，未更新快照')
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        if time.monotonic() > self.deadline:
                            raise CommerceError('同步超过4分钟，原快照保留')
                        raw.extend(chunk)
                        if len(raw) > 8 * 1024 * 1024:
                            raise CommerceError('淘宝响应超过大小限制，未更新快照')
            import json
            data = json.loads(raw)
        except (httpx.HTTPError, ValueError) as exc:
            if isinstance(exc, CommerceError):
                raise
            raise CommerceError('淘宝接口连接或响应异常，未更新快照') from None
        if not isinstance(data, dict):
            raise CommerceError('淘宝响应结构异常')
        if 'error_response' in data:
            # Do not persist upstream messages: some providers echo request credentials.
            raw_code = str((data['error_response'] or {}).get('code', 'unknown'))
            code = raw_code if re.fullmatch(r'[0-9]{1,6}', raw_code) else 'unknown'
            raise CommerceError(f'淘宝接口拒绝请求（错误码 {code}）；请核查授权有效期、接口权限或配额')
        key = method.removeprefix('taobao.').replace('.', '_') + '_response'
        if not isinstance(data.get(key), dict):
            raise CommerceError('淘宝响应缺少预期结果，未更新快照')
        return data[key]


def _list_field(container, field, child):
    value = container.get(field)
    if value is None:
        return []
    if not isinstance(value, dict) or not isinstance(value.get(child, []), list):
        raise CommerceError('淘宝列表结构无效')
    rows = value.get(child, [])
    if not all(isinstance(row, dict) for row in rows):
        raise CommerceError('淘宝列表包含无效记录')
    return rows


def _quantity(value):
    if value is None or value == '':
        return None
    if isinstance(value, bool) or not re.fullmatch(r'\d{1,12}', str(value)):
        raise CommerceError('库存数量字段无效，未更新快照')
    return int(value)


def _identifier(value):
    value = str(value or '')
    if not re.fullmatch(r'\d{1,24}', value):
        raise CommerceError('商品或 SKU 标识无效')
    return value


def fetch_inventory(client):
    items = {}
    for method, listing in [('taobao.items.onsale.get', 'onsale'), ('taobao.items.inventory.get', 'instock')]:
        seen = set()
        total_expected = None
        for page in range(1, MAX_ITEMS // PAGE_SIZE + 1):
            result = client.call(method, fields='num_iid,title,num,price,outer_id,modified,approve_status', page_no=page, page_size=PAGE_SIZE)
            total = _quantity(result.get('total_results'))
            if total is None or total > MAX_ITEMS:
                raise CommerceError('店铺列表总数缺失或超过2000条同步上限，未更新快照')
            if total_expected is not None and total_expected != total:
                raise CommerceError('同步期间商品列表发生变化，请重试；原快照保留')
            total_expected = total
            batch = _list_field(result, 'items', 'item')
            for item in batch:
                item_id = _identifier(item.get('num_iid'))
                if item_id in seen or item_id in items:
                    raise CommerceError('分页发现重复或移动中的商品，请重试；原快照保留')
                seen.add(item_id)
                items[item_id] = {**item, 'listing_status': listing}
            if len(items) > MAX_ITEMS or len(seen) > total:
                raise CommerceError('商品数超过上限或分页总数不一致，未更新快照')
            if len(seen) == total:
                break
            if not batch:
                raise CommerceError('商品分页提前结束，未更新快照')
        else:
            raise CommerceError('商品列表尚未完整读取，未更新快照')
    skus = {}
    ids = list(items)
    for offset in range(0, len(ids), 40):
        group = ids[offset:offset + 40]
        result = client.call('taobao.item.skus.get', num_iids=','.join(group), fields='sku_id,num_iid,quantity,price,outer_id,properties_name,modified')
        for sku in _list_field(result, 'skus', 'sku'):
            item_id, sku_id = _identifier(sku.get('num_iid')), _identifier(sku.get('sku_id'))
            if item_id not in group or sku_id in skus:
                raise CommerceError('SKU 响应包含非请求商品或重复 SKU')
            skus[sku_id] = sku
    rows = []
    grouped = {}
    for sku_id, sku in skus.items():
        grouped.setdefault(str(sku['num_iid']), []).append((sku_id, sku))
    for item_id, item in items.items():
        for sku_id, source in grouped.get(item_id, [('', item)]):
            rows.append({'item_id': item_id, 'sku_id': sku_id, 'title': str(item.get('title', ''))[:500],
                         'outer_id': str(source.get('outer_id', ''))[:200], 'properties': str(source.get('properties_name', ''))[:1000],
                         'quantity': _quantity(source.get('quantity') if sku_id else source.get('num')),
                         'price': money(source.get('price')), 'listing_status': item['listing_status'],
                         'level': 'sku' if sku_id else 'item', 'modified': str(source.get('modified', ''))[:40]})
    return rows, len(items)
