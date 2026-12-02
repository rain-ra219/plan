from __future__ import annotations

import uuid
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.chat_limits import ChatLimitError, chat_slot
from app.database import get_conn, get_model_profile_config, now_iso
from tools.customer_service import service as svc

router = APIRouter(prefix='/api/support', tags=['customer-service'])


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class NewSession(Input):
    customer: str = Field(default='模拟顾客', min_length=1, max_length=60)


class CustomerMessage(Input):
    content: str = Field(min_length=1, max_length=2000)
    request_id: str = Field(min_length=8, max_length=80)


class Action(Input):
    action: Literal['claim', 'reply', 'resume', 'close']
    revision: int = Field(ge=0)
    content: str = Field(default='', max_length=2000)


@contextmanager
def connection():
    try:
        with get_conn() as conn:
            yield conn
    except LookupError:
        raise HTTPException(404, '会话不存在') from None


@router.get('/overview')
def overview(request: Request, status: Literal['all', 'bot', 'waiting', 'human', 'closed'] = 'all',
             offset: int = Query(0, ge=0)):
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        svc.recover_expired(conn)
        config = get_model_profile_config(conn, 'text')
        # Filter before applying the page limit, so older pending work remains reachable.
        where, args = ('', ()) if status == 'all' else (' WHERE status=?', (status,))
        total = conn.execute('SELECT count(*) FROM support_sessions' + where, args).fetchone()[0]
        page_size = 100
        sessions = [dict(r) for r in conn.execute(
            'SELECT id,customer,status,reason,owner,revision,updated_at FROM support_sessions' + where
            + ' ORDER BY updated_at DESC,rowid DESC LIMIT ? OFFSET ?', (*args, page_size, offset))]
        return {'viewer_id': request.state.user_id, 'shop': '青禾生活 · 虚拟演示店', 'data_mode': 'synthetic',
                'model': config.get('model', ''), 'model_ready': bool(config.get('apiKey') and config.get('model')),
                'policy_version': svc.POLICY_VERSION, 'min_score': svc.MIN_SCORE, 'rules': svc.RULES,
                'articles': [dict(r) for r in conn.execute('SELECT * FROM support_articles WHERE enabled=1 ORDER BY rowid')],
                'sessions': sessions, 'sessions_total': total, 'status_filter': status,
                'offset': offset, 'page_size': page_size, 'has_more': offset + len(sessions) < total,
                'waiting_count': conn.execute("SELECT count(*) FROM support_sessions WHERE status='waiting'").fetchone()[0]}


@router.post('/sessions', status_code=201)
def create(payload: NewSession):
    with connection() as conn:
        sid = uuid.uuid4().hex
        conn.execute('INSERT INTO support_sessions(id,customer,created_at,updated_at) VALUES (?,?,?,?)',
                     (sid, payload.customer, now_iso(), now_iso()))
        return svc.detail(conn, sid)


@router.get('/sessions/{sid}')
def get_session(sid: str):
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        svc.recover_expired(conn)
        return svc.detail(conn, sid)


@router.post('/sessions/{sid}/messages')
def customer_message(sid: str, payload: CustomerMessage, request: Request):
    token = uuid.uuid4().hex
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        svc.recover_expired(conn)
        session = svc.detail(conn, sid)
        previous = conn.execute('SELECT content FROM support_messages WHERE session_id=? AND request_id=?', (sid, payload.request_id)).fetchone()
        if previous:
            if previous['content'] != payload.content:
                raise HTTPException(409, '请求编号已用于其他消息，请重新发送。')
            return session
        if session['status'] == 'closed' or session['processing']:
            raise HTTPException(409, '会话已结束或 AI 正在处理，请稍后刷新。')
        if len(session['messages']) >= 200:
            raise HTTPException(409, '演示会话已达 200 条消息，请新建会话。')
        svc.add_message(conn, sid, 'customer', payload.content, request.state.user_id, payload.request_id)
        conn.execute('UPDATE support_sessions SET revision=revision+1,updated_at=? WHERE id=?', (now_iso(), sid))
        if session['status'] != 'bot':
            return svc.detail(conn, sid)
        failures = session['failures'] + 1 if svc.dissatisfied(payload.content) else 0
        conn.execute('UPDATE support_sessions SET failures=? WHERE id=?', (failures, sid))
        reason = svc.hard_reason(payload.content) or ('连续两次反馈问题未解决。' if failures >= 2 else '')
        if reason:
            svc.handoff(conn, sid, reason)
            return svc.detail(conn, sid)
        config = get_model_profile_config(conn, 'text')
        articles = [dict(r) for r in conn.execute('SELECT * FROM support_articles WHERE enabled=1')]
        history = [{'role': m['role'], 'content': m['content']} for m in session['messages'][-10:]]
        conn.execute('UPDATE support_sessions SET pending=?,pending_at=? WHERE id=?', (token, now_iso(), sid))
    # Persist the inbound message before the network call; never hold a SQLite write lock over model I/O.
    try:
        with get_conn() as conn, chat_slot(conn, request.state.user_id):
            result = svc.decide(payload.content, history, articles, config)
    except ChatLimitError:
        result = {'reason': 'AI 接待额度或并发已达上限，请人工接续。'}
    except Exception:
        result = {'reason': 'AI 接待暂不可用，请人工接续。'}
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        current = conn.execute('SELECT * FROM support_sessions WHERE id=?', (sid,)).fetchone()
        if current['pending'] != token or current['status'] != 'bot':
            return svc.detail(conn, sid)  # A human took over while the model was running.
        if result.get('reason'):
            svc.handoff(conn, sid, result['reason'])
        else:
            svc.add_message(conn, sid, 'ai', result['answer'], evidence=result)
            conn.execute("UPDATE support_sessions SET pending='',pending_at='',revision=revision+1,updated_at=? WHERE id=?", (now_iso(), sid))
        return svc.detail(conn, sid)


@router.post('/sessions/{sid}/actions')
def action(sid: str, payload: Action, request: Request):
    actor = request.state.user_id
    with connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        session = svc.detail(conn, sid)
        if payload.revision != session['revision']:
            raise HTTPException(409, '会话已变化，请刷新后操作。')
        if session['status'] == 'closed':
            raise HTTPException(409, '会话已结束。')
        if payload.action == 'claim':
            if session['owner'] and session['owner'] != actor:
                raise HTTPException(409, '已有其他客服接待。')
            conn.execute("UPDATE support_sessions SET status='human',owner=?,pending='',pending_at='' WHERE id=?", (actor, sid))
            svc.add_message(conn, sid, 'system', '人工客服已接待，AI 自动回复已暂停。', actor)
        else:
            if session['status'] != 'human' or session['owner'] != actor:
                raise HTTPException(409, '请先接待该会话，再进行回复或状态操作。')
            if payload.action == 'reply':
                if not payload.content:
                    raise HTTPException(422, '回复内容不能为空。')
                svc.add_message(conn, sid, 'human', payload.content, actor)
            elif payload.action == 'resume':
                conn.execute("UPDATE support_sessions SET status='bot',owner='',reason='',failures=0 WHERE id=?", (sid,))
                svc.add_message(conn, sid, 'system', '客服已交回 AI，下一条顾客消息将重新评估。', actor)
            else:
                conn.execute("UPDATE support_sessions SET status='closed' WHERE id=?", (sid,))
                svc.add_message(conn, sid, 'system', '人工客服结束了本次会话。', actor)
        conn.execute('UPDATE support_sessions SET revision=revision+1,updated_at=? WHERE id=?', (now_iso(), sid))
        return svc.detail(conn, sid)
