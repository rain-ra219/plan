from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.database import get_conn
from tools.customer_service import inquiry
from tools.customer_service.sales_assistant import MemoryKey


ROOT = '/api/chat/trade-inbox/simulation'
BUYER_PATHS = {ROOT + '/buyer', ROOT + '/buyer/messages'}
router = APIRouter(prefix=ROOT, tags=['inquiry-simulation'])


class Payload(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Invite(Payload):
    thread: UUID | None = None


class Message(Payload):
    id: UUID
    content: str = Field(min_length=1, max_length=2000)


class BuyerMessage(Message):
    name: str = Field(min_length=1, max_length=60)
    company: str = Field(default='', max_length=100)
    country: str = Field(default='', max_length=50)


class Reply(Message):
    expected: UUID


class MemoryEdit(Payload):
    revision: int = Field(ge=0)
    values: dict[MemoryKey, Annotated[str, Field(max_length=100)] | None] = Field(min_length=1)


@router.patch('/threads/{thread}/memory')
def edit_memory(thread: UUID, payload: MemoryEdit, request: Request):
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        return inquiry.correct_memory(conn, request.state.user_id, str(thread), payload.revision, payload.values)


@router.post('/invites')
def new_invite(payload: Invite, request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    with get_conn() as conn:
        return inquiry.invite(conn, request.state.user_id, str(payload.thread) if payload.thread else None)


@router.get('/buyer')
def buyer_read(response: Response, x_simulation_link: str = Header(default=''), before: int | None = Query(None, gt=0)):
    response.headers['Cache-Control'] = 'no-store'
    with get_conn() as conn:
        conn.execute('BEGIN')
        owner, thread = inquiry.buyer_scope(conn, x_simulation_link)
        if not conn.execute('SELECT 1 FROM inquiry_demo_customers WHERE thread=? AND owner=?', (thread, owner)).fetchone():
            return {'items': [], 'more': False}
        return inquiry.timeline(conn, owner, thread, buyer=True, before=before)


@router.post('/buyer/messages')
def buyer_send(payload: BuyerMessage, x_simulation_link: str = Header(default='')):
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        owner, thread = inquiry.buyer_scope(conn, x_simulation_link)
        return inquiry.post(conn, owner, thread, str(payload.id), payload.content, profile=payload)


@router.get('/inbox')
def my_inbox(request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    with get_conn() as conn:
        return {'seller': request.state.username, 'customers': inquiry.inbox(conn, request.state.user_id)}


@router.get('/threads/{thread}')
def detail(thread: UUID, request: Request, response: Response, before: int | None = Query(None, gt=0)):
    response.headers['Cache-Control'] = 'no-store'
    with get_conn() as conn:
        conn.execute('BEGIN')
        return inquiry.timeline(conn, request.state.user_id, str(thread), before=before)


@router.post('/threads/{thread}/reply')
def reply(thread: UUID, payload: Reply, request: Request):
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        return inquiry.post(conn, request.state.user_id, str(thread), str(payload.id), payload.content,
                            expected=str(payload.expected))


@router.post('/threads/{thread}/retry/{message_id}')
def retry(thread: UUID, message_id: UUID, request: Request):
    with get_conn() as conn:
        conn.execute('BEGIN IMMEDIATE')
        last = inquiry.check_latest(conn, request.state.user_id, str(thread), str(message_id))
        if last['status'] != 'failed':
            raise HTTPException(409, '只能重试最新一条拟稿失败的询盘。')
        inquiry.queue_draft(conn, str(thread), last['seq'], retry=True)
        return {'status': 'pending'}
