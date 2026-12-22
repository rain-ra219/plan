import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth import create_session_token
from app.main import app
from app.routers import trade_inbox
from tools.commerce.taobao import sign_top
from tools.customer_service import alibaba_im as im
from tools.customer_service import sales_assistant


ROOT = '/api/chat/trade-inbox'


@pytest.fixture
def employees(monkeypatch, temp_db):
    monkeypatch.setenv('APP_SESSION_SECRET', 'test-session-secret')
    monkeypatch.setenv('ALIBABA_IM_APP_KEY', 'test-key')
    monkeypatch.setenv('ALIBABA_IM_APP_SECRET', 'test-secret')
    monkeypatch.setenv('ALIBABA_IM_BINDINGS', json.dumps({user: dict(seller_account_id=seller, self_account_id=999)
                                                          for user, seller in [('alice', 101), ('bob', 102)]}))
    clients = []
    with temp_db.get_conn() as conn:
        for user in ('alice', 'bob'):
            conn.execute("INSERT INTO users(id,username,password_hash,role,created_at,updated_at) VALUES (?,?,'hash','user','','')", (user, user))
            conn.execute("UPDATE users SET department='commerce' WHERE id=?", (user,))
            client = TestClient(app)
            client.cookies.set('plan_session', create_session_token(user, user, 'user'))
            clients.append(client)
    return clients


def simulate_gateway(monkeypatch, *, malformed=False):
    def reply(url, data, timeout):
        assert url == im.GATEWAY and data['sign'] == sign_top(data, 'test-secret') and 'session' not in data
        method = data['method']
        params = json.loads(data['params'])
        if method == im.CONVERSATIONS:
            assert params['seller_account_id'] == 101
            rows = [] if params['limit_time_stamp'] == 450 else [{'conversation_id': 'sale/鞋', 'latest_message_time': 500}]
            tag = 'conversation_d_t_o'
        else:
            assert params['self_account_id'] == 999 and params['forward'] is False
            tag = 'message_d_t_o'
            rows = [dict(conversation_id=conv, message_id=str(index), sender_account_id=sender,
                         receiver_account_id=receiver, send_time=index, content=content)
                    for index, conv, sender, receiver, content in [(4, 'sale/鞋', 600, 101, 'What sizes?'),
                        (3, 'other', 123, 101, 'other thread'), (2, 'sale/鞋', 555, 102, 'private'),
                        (1, 'sale/鞋', 101, 600, '{"text":"Hello"}')]]
        page = dict(list={tag: rows}, has_more=method == im.CONVERSATIONS and bool(rows), next_time_stamp=450)
        body = {'error_response': {'code': 50, 'sub_msg': 'secret-value'}} if malformed else {
            method.replace('.', '_') + '_response': {'result': {'success': True, 'data': page}}}
        return httpx.Response(200, json=body, request=httpx.Request('POST', url))
    monkeypatch.setattr(im.httpx, 'post', reply)


def test_signed_gateway_paging_employee_scope_and_draft(employees, monkeypatch):
    alice, bob = employees
    simulate_gateway(monkeypatch)
    page = alice.get(ROOT + '/conversations').json()
    row = page['items'][0]
    assert alice.get(ROOT + '/conversations', params={'cursor': page['next_cursor']}).json()['items'] == []
    thread = dict(conversation=row['id'], ticket=row['ticket'])
    assert bob.post(ROOT + '/messages', json=thread).status_code == 404
    assert alice.post(ROOT + '/messages', json={**thread, 'conversation': 'other'}).status_code == 404
    assert alice.post(ROOT + '/messages', json={**thread, 'seller_account_id': 102}).status_code == 422
    history = alice.post(ROOT + '/messages', json=thread).json()['items']
    assert [(item['text'], item['own']) for item in history] == [('Hello', True), ('What sizes?', False)]
    assert alice.post(ROOT + '/draft', json=dict(**thread, message_id='1')).status_code == 409
    latest = dict(**thread, message_id='4')
    assert bob.post(ROOT + '/draft', json=latest).status_code == 404
    assert alice.post(ROOT + '/draft', json=latest).status_code == 403
    monkeypatch.setattr(trade_inbox, 'chat_access_scope', lambda conn, request: (['kb-alice'], 'text'))
    def retrieve(conn, bases, query):
        assert bases == ['kb-alice'] and 'What sizes?' in query
        return [{'text': 'Small and large', 'filename': 'sizes.pdf'}]
    monkeypatch.setattr(trade_inbox, 'search_knowledge_bases', retrieve)
    monkeypatch.setattr(trade_inbox, 'get_model_profile_config_by_id', lambda *_: {})
    def model(prompt, **kwargs):
        assert 'private' not in prompt and 'Small and large' in prompt
        return 'We have small and large sizes.'
    monkeypatch.setattr(trade_inbox, 'generate_text', model)
    result = alice.post(ROOT + '/draft', json=latest).json()
    assert result['text'] == 'We have small and large sizes.' and result['sources'][0]['filename'] == 'sizes.pdf'


def test_unconfigured_demo_and_errors(employees, monkeypatch):
    alice, _ = employees
    simulate_gateway(monkeypatch, malformed=True)
    error = alice.get(ROOT + '/conversations')
    assert error.status_code == 502 and 'secret-value' not in error.text
    monkeypatch.delenv('ALIBABA_IM_BINDINGS')
    assert alice.get(ROOT + '/conversations').status_code == 409
    assert TestClient(app).get(ROOT + '/conversations').status_code == 401


def test_duplicate_binding_fails_closed(employees, monkeypatch):
    one = {'seller_account_id': 1, 'self_account_id': 999}
    monkeypatch.setenv('ALIBABA_IM_BINDINGS', json.dumps(dict(alice=one, bob=one)))
    assert employees[0].get(ROOT + '/conversations').status_code == 503


def test_inbound_context_queries_evidence_and_isolation(employees, monkeypatch, temp_db):
    alice, bob = employees
    endpoint = ROOT + '/example/' + str(uuid4())
    calls = []
    monkeypatch.setattr(trade_inbox, 'get_model_profile_config', lambda *_: {'apiKey': 'test', 'model': 'test-model'})

    def model(prompt, **kwargs):
        data = json.loads(prompt)
        calls.append(data)
        if isinstance(data, list):
            return json.dumps({'sku': 'AX-17', 'topics': ['fitment', 'inventory'] if len(data) == 1 else ['shipping']})
        return ' / '.join(item['text'] for item in data['evidence'])

    monkeypatch.setattr(sales_assistant, 'generate_text', model)
    with temp_db.get_conn() as conn:
        conn.execute("UPDATE sales_demo_inventory SET reserved=17 WHERE sku='AX-17'")
    def send(role, content):
        msg = dict(id=str(uuid4()), role=role, content=content)
        assert alice.post(endpoint + '/messages', json=msg).is_success
        return msg

    first = send('customer', 'Will AX-17 fit my Ford Ranger? Can I order 10?')
    url = endpoint + '/draft/' + first['id']
    assert bob.get(endpoint).json() == [] and bob.post(url).status_code == 409
    result = alice.post(url).json()
    assert result['context_count'] == 1 and '可售 15 件' in result['text']
    assert {s['kind'] for s in result['sources']} == {'数据库', '知识库'}
    assert alice.post(url).json() == result and len(calls) == 2
    assert alice.post(endpoint + '/messages', json=first).is_success
    assert alice.post(endpoint + '/messages', json={**first, 'content': 'different'}).status_code == 409
    send('salesperson', 'Which engine is it?')
    follow = send('customer', '2.0L diesel. When can you ship them?')
    assert alice.post(url).status_code == 409
    result = alice.post(endpoint + '/draft/' + follow['id']).json()
    assert result['context_count'] == 3 and '两个工作日' in result['text']
    assert calls[-1]['conversation'][1]['content'] == 'Which engine is it?'
    assert alice.get(endpoint).json()[-1]['draft'] == result


def test_inbound_survives_model_error_and_reads_missing_sku(employees, monkeypatch):
    alice, _ = employees
    endpoint = ROOT + '/example/' + str(uuid4())
    msg = dict(id=str(uuid4()), role='customer', content='How many XX-404 are available?')
    assert alice.post(endpoint + '/messages', json=msg).is_success
    url = endpoint + '/draft/' + msg['id']
    monkeypatch.setattr(trade_inbox, 'get_model_profile_config', lambda *_: {})
    assert alice.post(url).status_code == 503
    monkeypatch.setattr(trade_inbox, 'get_model_profile_config', lambda *_: {'apiKey': 'test', 'model': 'test-model'})
    monkeypatch.setattr(sales_assistant, 'generate_text', lambda *a, **kw: 'bad plan')
    assert alice.post(url).status_code == 502 and alice.get(endpoint).json()[0]['draft'] is None
    outputs = iter(['{"topics":["inventory"],"sku":"XX-404"}', 'I will check availability.'])
    monkeypatch.setattr(sales_assistant, 'generate_text', lambda *a, **kw: next(outputs))
    result = alice.post(url).json()
    assert result['sources'][0]['matched'] is False and '没有对应' in result['sources'][0]['text']
