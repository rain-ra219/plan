import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import HTTPException

from tools.commerce.taobao import sign_top


CONVERSATIONS = 'alibaba.interaction.im.conversation.list.query'
MESSAGES = 'alibaba.interaction.im.message.list.query'
GATEWAY = 'https://eco.taobao.com/router/rest'


@dataclass(frozen=True)
class Binding:
    user: str
    seller: int
    shop: int
    key: str
    secret: str

    def ticket(self, conversation):
        scope = json.dumps([self.user, self.shop, self.seller, self.key, conversation], ensure_ascii=False)
        return hmac.new(self.secret.encode(), scope.encode(), hashlib.sha256).hexdigest()


def binding_for(user):
    try:
        bindings = json.loads(os.getenv('ALIBABA_IM_BINDINGS') or '{}')
        if not isinstance(bindings, dict):
            raise ValueError
        sellers = set()
        for item in bindings.values():
            seller, shop = int(str(item['seller_account_id'])), int(str(item['self_account_id']))
            if min(seller, shop) < 1 or seller in sellers:
                raise ValueError
            sellers.add(seller)
    except (KeyError, TypeError, ValueError):
        raise HTTPException(503, '国际站员工绑定配置有误，请管理员检查账号 ID 是否有效且唯一。') from None
    item = bindings.get(user)
    if item is None:
        raise HTTPException(409, '当前员工尚未绑定国际站卖家账号。可先查看示例会话。')
    key = os.getenv('ALIBABA_IM_APP_KEY', '').strip()
    secret = os.getenv('ALIBABA_IM_APP_SECRET', '').strip()
    if not key or not secret:
        raise HTTPException(503, '请管理员配置国际站应用凭据。')
    return Binding(user, int(item['seller_account_id']), int(item['self_account_id']), key, secret)


def query_page(binding, method, params):
    form = dict(method=method, app_key=binding.key, v='2.0', format='json', sign_method='md5',
                timestamp=datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S'),
                params=json.dumps(params, ensure_ascii=False, separators=(',', ':')))
    form['sign'] = sign_top(form, binding.secret)
    try:
        response = httpx.post(GATEWAY, data=form, timeout=15)
        response.raise_for_status()
        body = response.json()
        if 'error_response' in body:
            code = str(body['error_response'].get('code', ''))
            raise HTTPException(502, f'国际站拒绝读取（错误码 {code if code.isdecimal() else "未知"}），请检查应用权限及账号绑定。')
        result = body[method.replace('.', '_') + '_response']['result']
        if result.get('success') is not True:
            raise HTTPException(502, '国际站查询失败，请检查应用权限及账号绑定。')
        data = result['data']
        tag = 'conversation_d_t_o' if method == CONVERSATIONS else 'message_d_t_o'
        entries = data.get('list', {})
        rows = entries[tag] if entries else []
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError
        if not isinstance(data['has_more'], bool):
            raise ValueError
        cursor = int(data['next_time_stamp']) if data['has_more'] else None
        if cursor is not None and not 0 < cursor < params['limit_time_stamp']:
            raise ValueError
        return rows, cursor
    except (httpx.HTTPError, KeyError, AttributeError, TypeError, ValueError):
        raise HTTPException(502, '国际站响应异常，请稍后刷新。') from None


def before(cursor):
    return cursor or time.time_ns() // 1_000_000 + 1


def list_conversations(binding, cursor):
    rows, next_cursor = query_page(binding, CONVERSATIONS, dict(seller_account_id=binding.seller, count=30, limit_time_stamp=before(cursor)))
    try:
        items = {row['conversation_id']: dict(id=row['conversation_id'], time=int(row['latest_message_time']),
                 ticket=binding.ticket(row['conversation_id'])) for row in rows if row.get('conversation_id')}
    except (KeyError, TypeError, ValueError):
        raise HTTPException(502, '国际站会话格式异常。') from None
    return dict(items=sorted(items.values(), key=lambda item: item['time'], reverse=True), next_cursor=next_cursor)


def message_text(content):
    if not isinstance(content, str) or not content.strip():
        return None
    if not content.lstrip().startswith(('{', '[')):
        return content
    try:
        obj = json.loads(content)
    except ValueError:
        return None
    if isinstance(obj, dict) and isinstance(obj.get('text'), str):
        return obj['text'] or None
    return None


def read_messages(binding, conversation, ticket, cursor=None):
    if not hmac.compare_digest(binding.ticket(conversation), ticket):
        raise HTTPException(404, '会话不存在')
    rows, next_cursor = query_page(binding, MESSAGES, dict(conversation_id=conversation, self_account_id=binding.shop,
                                  count=50, forward=False, limit_time_stamp=before(cursor)))
    items = {}
    try:
        for row in rows:
            if row['conversation_id'] != conversation:
                continue
            sender, receiver = int(row['sender_account_id']), int(row['receiver_account_id'])
            if binding.seller not in (sender, receiver):
                continue
            mid = str(row['message_id'])
            items[mid] = dict(id=mid, time=int(row['send_time']), own=sender == binding.seller,
                              text=message_text(row.get('content')))
    except (ValueError, KeyError, TypeError):
        raise HTTPException(502, '国际站消息格式异常。') from None
    return dict(items=sorted(items.values(), key=lambda item: (item['time'], item['id'])), next_cursor=next_cursor)
