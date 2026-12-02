from __future__ import annotations

import csv
import io
import json
from contextlib import contextmanager
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from app.chat_limits import ChatLimitError, chat_slot
from app.database import from_json, get_conn, now_iso
from app.mcp_client import LEGACY_PROTOCOL_VERSION, MCP_PROTOCOL_VERSION, McpClientError
from tools.commerce import imports, operations, operations_ai
from tools.commerce.service import new_id
from tools.commerce.taobao import CommerceError

router = APIRouter(prefix='/api/commerce/operations', tags=['commerce-operations'])
Kind = Literal['catalog', 'orders', 'stock']


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class SourceInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    platform: Literal['xiaohongshu', 'taobao', 'tmall', 'other'] = 'xiaohongshu'
    data_mode: Literal['merchant', 'sample'] = 'merchant'
    currency: Literal['CNY', 'USD', 'GBP', 'EUR', 'HKD'] = 'CNY'


class Scope(StrictModel):
    source_id: str = Field(min_length=1, max_length=80)
    lookback: Literal[7, 30] = 7


class Question(Scope):
    question: str = Field(min_length=2, max_length=2000)


class TodoInput(StrictModel):
    status: Literal['open', 'in_progress', 'resolved', 'dismissed']
    assignee: str = Field(default='', max_length=80)
    due_date: str = Field(default='', max_length=10)
    note: str = Field(default='', max_length=500)


@contextmanager
def operation_conn():
    try:
        with get_conn() as conn:
            yield conn
    except ChatLimitError as exc:
        raise HTTPException(429, str(exc)) from None
    except (CommerceError, McpClientError) as exc:
        raise HTTPException(400, str(exc)) from None


def list_sources(conn):
    return [dict(r) for r in conn.execute('SELECT * FROM commerce_sources ORDER BY created_at DESC,id')]


def insert_source(conn, payload, actor):
    conn.execute('BEGIN IMMEDIATE')
    if conn.execute('SELECT count(*) FROM commerce_sources').fetchone()[0] >= 30:
        raise CommerceError('本版本最多保存30个报表来源')
    sid = new_id('source')
    conn.execute('INSERT INTO commerce_sources(id,name,platform,data_mode,created_by,created_at,currency) VALUES (?,?,?,?,?,?,?)',
                 (sid, payload.name, payload.platform, payload.data_mode, actor, now_iso(), payload.currency))
    return imports.source(conn, sid)


@router.get('/sources')
def sources():
    with operation_conn() as conn:
        return list_sources(conn)


@router.post('/sources', status_code=201)
def create_source(payload: SourceInput, request: Request):
    with operation_conn() as conn:
        return insert_source(conn, payload, request.state.user_id)


def upload_bytes(file):
    if not (file.filename or '').lower().endswith('.csv'):
        raise HTTPException(400, '当前支持 CSV；Excel 报表请先另存为 CSV UTF-8')
    raw = file.file.read(imports.MAX_BYTES + 1)
    if len(raw) > imports.MAX_BYTES:
        raise HTTPException(413, 'CSV 文件不能超过2MB')
    return raw


@router.post('/imports/inspect')
def inspect_import(kind: Kind = Form(...), file: UploadFile = File(...)):
    with operation_conn():
        return imports.inspect_csv(upload_bytes(file), kind)


@router.post('/imports/preview')
def preview_import(request: Request, source_id: str = Form(..., max_length=80), kind: Kind = Form(...),
                   mapping: str = Form(..., max_length=10000), metadata: str = Form('{}', max_length=2000),
                   file: UploadFile = File(...)):
    try:
        columns, meta = json.loads(mapping), json.loads(metadata)
    except (ValueError, TypeError):
        raise HTTPException(400, '列映射或导入说明不是有效 JSON') from None
    raw = upload_bytes(file)
    with operation_conn() as conn:
        return imports.preview(conn, source_id, kind, raw, columns, meta, file.filename, request.state.user_id)


@router.post('/imports/{batch_id}/commit')
def commit_import(batch_id: str, request: Request):
    with operation_conn() as conn:
        return imports.commit(conn, batch_id, request.state.user_id)


@router.post('/imports/{batch_id}/revert')
def revert_import(batch_id: str, request: Request):
    with operation_conn() as conn:
        return imports.revert(conn, batch_id, request.state.user_id)


@router.get('/templates/{kind}.csv')
def download_template(kind: Kind):
    return Response(imports.template(kind), media_type='text/csv',
                    headers={'Content-Disposition': f'attachment; filename="commerce-{kind}.csv"'})


@router.get('/report')
def read_report(source_id: str = Query(..., max_length=80), lookback: int = Query(7, ge=7, le=30)):
    with operation_conn() as conn:
        conn.execute('BEGIN')
        return operations.report(conn, source_id, lookback)


@router.post('/evaluate')
def evaluate(payload: Scope, request: Request):
    with operation_conn() as conn:
        return operations.evaluate(conn, payload.source_id, request.state.user_id, payload.lookback)


@router.patch('/todos/{todo_id}')
def update_todo(todo_id: str, payload: TodoInput, request: Request):
    with operation_conn() as conn:
        return operations.update_todo(conn, todo_id, payload.model_dump(), request.state.user_id)


@router.get('/todos/{todo_id}/events')
def todo_events(todo_id: str):
    with operation_conn() as conn:
        return [{**dict(r), 'detail': from_json(r['detail_json'], {})} for r in conn.execute(
            'SELECT * FROM commerce_todo_events WHERE todo_id=? ORDER BY id DESC LIMIT 100', (todo_id,))]


@router.post('/ask')
def ask(payload: Question, request: Request):
    with operation_conn() as conn:
        with chat_slot(conn, request.state.user_id):
            return operations_ai.ask(conn, payload.source_id, payload.question, payload.lookback)


@router.post('/demo', status_code=201)
def demo(request: Request):
    """Explicit synthetic fixture. Always a separate sample source; never writes merchant sources."""
    today = imports.day(now_iso()[:10])
    left, right = today - timedelta(days=7), today - timedelta(days=1)
    with operation_conn() as conn:
        origin = insert_source(conn, SourceInput(name='小红书开店演练（合成数据）', data_mode='sample'), request.state.user_id)
        conn.commit()
        rows = {
            'catalog': [['XHS-DEMO-A', 'CUP-A', '演示陶瓷杯', 5, 2], ['XHS-DEMO-B', 'BAG-B', '演示帆布包', 3, 2],
                        ['XHS-DEMO-C', 'BOX-C', '演示收纳盒', 3, 2]],
            'orders': [[f'DEMO-{i}', '1', 'XHS-DEMO-A', (left + timedelta(days=i)).isoformat(), 3, 'completed', 0, '89.70'] for i in range(7)],
            'stock': [['XHS-DEMO-A', 4, 0, ''], ['XHS-DEMO-B', 50, 0, ''], ['XHS-DEMO-C', 8, 0, '']],
        }
        rows['orders'] += [['DEMO-B', '1', 'XHS-DEMO-B', right.isoformat(), 8, 'completed', 1, '159.20'],
                           ['DEMO-CANCEL', '1', 'XHS-DEMO-A', right.isoformat(), 99, 'cancelled', 0, '0']]
        for kind, values in rows.items():
            stream = io.StringIO(newline='')
            writer = csv.writer(stream)
            writer.writerow(imports.FIELDS[kind])
            writer.writerows(values)
            meta = {'as_of': today.isoformat(), 'available_confirmed': True} if kind == 'stock' else (
                {'period_start': left.isoformat(), 'period_end': right.isoformat(), 'complete_period': True} if kind == 'orders' else {})
            preview = imports.preview(conn, origin['id'], kind, stream.getvalue().encode(), {key: key for key in imports.FIELDS[kind]},
                                      meta, f'synthetic-{kind}.csv', request.state.user_id)
            conn.commit()
            imports.commit(conn, preview['batch_id'], request.state.user_id)
            conn.commit()
        operations.evaluate(conn, origin['id'], request.state.user_id)
        return origin


SOURCES_TOOL = {'name': 'commerce_sources_list', 'title': '列出电商报表来源',
    'description': '列出管理员已导入的独立数据来源，区分商家数据和合成演示数据。先取得source_id再查询报表。',
    'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    'annotations': {'readOnlyHint': True, 'destructiveHint': False, 'openWorldHint': False}}


@router.post('/mcp')
def mcp(payload: dict):
    """Stateless JSON HTTP MCP; protected by the same admin middleware as the workbench."""
    rpc_id, method = payload.get('id'), payload.get('method')

    def error(code, message):
        return {'jsonrpc': '2.0', 'id': rpc_id, 'error': {'code': code, 'message': message}}

    if payload.get('jsonrpc') != '2.0' or not isinstance(method, str) or isinstance(rpc_id, (dict, list, bool)):
        return error(-32600, 'Invalid Request')
    if 'id' not in payload:
        return Response(status_code=202)
    params = payload.get('params', {})
    if not isinstance(params, dict):
        return error(-32602, 'Invalid params')
    info = {'name': 'plan-commerce-operations', 'version': '1.0.0'}
    result = {'resultType': 'complete'}
    if method == 'server/discover':
        result.update(supportedVersions=[MCP_PROTOCOL_VERSION, LEGACY_PROTOCOL_VERSION], capabilities={'tools': {}},
                      _meta={'io.modelcontextprotocol/serverInfo': info})
    elif method == 'initialize':
        result.update(protocolVersion=LEGACY_PROTOCOL_VERSION, serverInfo=info, capabilities={'tools': {}})
    elif method == 'ping':
        pass
    elif method == 'tools/list':
        result['tools'] = [SOURCES_TOOL, operations_ai.TOOL]
    elif method == 'tools/call':
        try:
            with get_conn() as conn:
                conn.execute('BEGIN')
                arguments = params.get('arguments', {})
                if params.get('name') == SOURCES_TOOL['name']:
                    operations_ai.validate_tool_arguments(SOURCES_TOOL['inputSchema'], arguments)
                    data = {'sources': list_sources(conn)}
                elif params.get('name') == operations_ai.TOOL['name']:
                    data = operations_ai.read_tool(conn, arguments)
                else:
                    return error(-32602, 'Unknown tool')
                result.update(content=[{'type': 'text', 'text': json.dumps(data, ensure_ascii=False)}], structuredContent=data, isError=False)
        except (CommerceError, McpClientError) as exc:
            result.update(isError=True, content=[{'type': 'text', 'text': str(exc)}])
    else:
        return error(-32601, 'Method not found')
    return {'jsonrpc': '2.0', 'id': rpc_id, 'result': result}
