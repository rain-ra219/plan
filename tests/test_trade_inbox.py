import json
from datetime import timedelta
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
from tools.customer_service import inquiry


ROOT = '/api/chat/trade-inbox'
SIM = ROOT + '/simulation'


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


def buyer_window(seller, thread=None):
    response = seller.post(SIM + '/invites', json={'thread': thread})
    assert response.status_code == 200
    return TestClient(app, headers={'x-simulation-link': response.json()['ticket']})


def inbound(content='Can I order 10 AX-17 units?'):
    return {'id': str(uuid4()), 'name': 'Taylor', 'company': 'Sample', 'country': 'US', 'content': content}


@pytest.fixture
def advance(monkeypatch):
    current = inquiry.clock()
    monkeypatch.setattr(inquiry, 'clock', lambda: current)

    def tick(seconds):
        nonlocal current
        current += timedelta(seconds=seconds)
    return tick


def test_dual_window_auto_create_ai_handoff_and_owner_scope(employees, monkeypatch, temp_db, advance):
    alice, bob = employees
    buyer = buyer_window(alice)
    assert buyer.get(SIM + '/buyer').json()['items'] == []
    assert alice.get(SIM + '/inbox').json()['customers'] == []
    assert buyer.get(SIM + '/inbox').status_code == 401
    assert TestClient(app).get(SIM + '/buyer').status_code == 404
    message = inbound()
    assert buyer.post(SIM + '/buyer/messages', json={**message, 'role': 'salesperson'}).status_code == 422
    for _ in range(2):
        assert buyer.post(SIM + '/buyer/messages', json=message).status_code == 200
    assert buyer.post(SIM + '/buyer/messages', json={**message, 'content': 'altered'}).status_code == 409
    profile, = alice.get(SIM + '/inbox').json()['customers']
    thread = profile['thread']
    path = SIM + '/threads/' + thread
    assert profile['name'] == 'Taylor' and profile['waiting'] and profile['job_status'] == 'pending'
    assert bob.get(SIM + '/inbox').json()['customers'] == []
    assert bob.get(path).status_code == 404
    assert bob.post(SIM + '/invites', json={'thread': thread}).status_code == 404
    monkeypatch.setattr(inquiry, 'get_model_profile_config', lambda *_: {'model': 'test', 'apiKey': 'fixture'})
    outputs = iter(['{"topics":["inventory"],"sku":"AX-17","summary":"询问 10 件库存"}', 'Private draft: 24 available.'])
    monkeypatch.setattr(sales_assistant, 'generate_text', lambda *_args, **_kwargs: next(outputs))
    assert not inquiry.process_next()
    advance(5)
    assert inquiry.process_next() and not inquiry.process_next()
    detail = alice.get(path).json()
    assert detail['status'] == 'success' and '24' in detail['draft']['sources'][0]['text']
    visible = buyer.get(SIM + '/buyer')
    assert 'Private draft' not in visible.text and 'draft' not in visible.json() and 'sources' not in visible.text
    reply = dict(id=str(uuid4()), expected=message['id'], content='Yes, we can supply 10.')
    assert bob.post(path + '/reply', json=reply).status_code == 404
    for _ in range(2):
        assert alice.post(path + '/reply', json=reply).is_success
    assert alice.post(path + '/reply', json={**reply, 'id': str(uuid4())}).status_code == 409
    assert [row['content'] for row in buyer.get(SIM + '/buyer').json()['items']] == [message['content'], reply['content']]
    assert alice.get(path).json()['draft']['summary'] == '询问 10 件库存'
    assert '询问 10 件库存' not in buyer.get(SIM + '/buyer').text
    assert not alice.get(SIM + '/inbox').json()['customers'][0]['waiting']
    reopened = buyer_window(alice, thread)
    assert reopened.get(SIM + '/buyer').json() == buyer.get(SIM + '/buyer').json()
    assert reopened.post(SIM + '/buyer/messages', json=inbound('When can you ship?')).is_success
    assert len(alice.get(SIM + '/inbox').json()['customers']) == 1
    assert len(alice.get(path).json()['items']) == 3
    assert buyer_window(bob).get(SIM + '/buyer').json()['items'] == []
    with temp_db.get_conn() as conn:
        assert conn.execute('SELECT count(*) FROM customers').fetchone()[0] == 0
        conn.execute('UPDATE inquiry_demo_links SET expires=0')
    assert buyer.get(SIM + '/buyer').status_code == 404


def test_dual_window_stale_draft_and_manual_fallback(employees, monkeypatch, advance):
    alice, _ = employees
    buyer = buyer_window(alice)
    original, update = inbound(), inbound('Actually 30, please.')
    buyer.post(SIM + '/buyer/messages', json=original).raise_for_status()
    path = SIM + '/threads/' + alice.get(SIM + '/inbox').json()['customers'][0]['thread']
    monkeypatch.setattr(inquiry, 'get_model_profile_config', lambda *_: {'model': 'test', 'apiKey': 'fixture'})

    def change_quantity(*args):
        buyer.post(SIM + '/buyer/messages', json=update).raise_for_status()
        return {'text': 'Obsolete draft for 10', 'memory_updates': {'quantity': {'value': '10'}}}

    monkeypatch.setattr(sales_assistant, 'compose', change_quantity)
    advance(5)
    assert inquiry.process_next()
    assert 'Obsolete' not in alice.get(path).text
    assert not alice.get(path).json()['memory']
    reply = dict(id=str(uuid4()), expected=original['id'], content='I will check.')
    assert alice.post(path + '/reply', json=reply).status_code == 409
    monkeypatch.setattr(inquiry, 'get_model_profile_config', lambda *_: {})
    advance(5)
    assert inquiry.process_next() and alice.get(path).json()['status'] == 'failed'
    assert alice.post(path + '/retry/' + update['id']).is_success
    assert alice.post(path + '/retry/' + update['id']).status_code == 409
    assert alice.post(path + '/reply', json={**reply, 'expected': update['id']}).is_success
    assert inquiry.process_next() and not inquiry.process_next()
    assert buyer.get(SIM + '/buyer').json()['items'][-1]['content'] == 'I will check.'


@pytest.mark.parametrize('phrase,quantity,expected', [
    ('Actually I need 30.', 30, True), ('改为30件', '30', True), ('I need 130 units', '30', False),
    ('I need 30.5 kg', '30', False), ('Need AX-30', '30', False),
])
def test_memory_requires_actual_quantity_in_buyer_text(phrase, quantity, expected):
    plan = sales_assistant.Lookups(topics=['inventory'], sku='', facts={'quantity': quantity})
    group = [dict(id='buyer', role='customer', content=phrase, created_at='2026-12-01')]
    updates = sales_assistant.extract_updates(plan, group)
    assert ('quantity' in updates) == expected
    if expected:
        assert updates['quantity']['value'] == '30'


def test_quiet_window_order_dedup_and_memory(employees, monkeypatch, advance, temp_db):
    alice, bob = employees
    buyer = buyer_window(alice)
    requests = []
    monkeypatch.setattr(inquiry, 'get_model_profile_config', lambda *_: {'apiKey': 'fixture', 'model': 'mock'})

    def generate(prompt, **kwargs):
        data = json.loads(prompt)
        requests.append(data)
        if isinstance(data, list):
            return json.dumps({'topics': ['inventory', 'fitment'], 'sku': 'AX-17', 'facts': {
                'sku': 'AX-17', 'vehicle': '2020 Ford Ranger', 'engine': '2.0L diesel',
                'quantity': '30', 'destination': 'not in buyer text'}})
        return 'We have 24 units available.'

    monkeypatch.setattr(sales_assistant, 'generate_text', generate)
    texts = ['I need AX-17', '2020 Ford Ranger', '2.0L diesel', '10 units', 'Correction: 30 units']
    for index, text in enumerate(texts):
        if index:
            advance(2)
        message = inbound(text)
        buyer.post(SIM + '/buyer/messages', json=message).raise_for_status()
        assert not inquiry.process_next()
    path = SIM + '/threads/' + alice.get(SIM + '/inbox').json()['customers'][0]['thread']
    advance(4.9)
    buyer.post(SIM + '/buyer/messages', json=message).raise_for_status()
    assert not inquiry.process_next()
    assert alice.get(path).json()['batch_count'] == len(texts)
    with temp_db.get_conn() as conn:
        assert conn.execute('SELECT COUNT(*) FROM task_queue WHERE source=?', (inquiry.SOURCE,)).fetchone()[0] == 1
    advance(0.1)
    assert inquiry.process_next() and not inquiry.process_next()
    assert len(requests) == 2 and [item['content'] for item in requests[0]] == texts
    state = alice.get(path).json()
    assert state['draft']['batch_count'] == 5 and state['memory']['quantity']['value'] == '30'
    assert state['memory']['quantity']['source_id'] == message['id'] and 'destination' not in state['memory']
    assert 'memory' not in buyer.get(SIM + '/buyer').json() and 'memory_updates' not in state['draft']
    edit = {'revision': state['memory_revision'], 'values': {'quantity': None, 'destination': 'Texas'}}
    assert bob.patch(path + '/memory', json=edit).status_code == 404
    assert alice.patch(path + '/memory', json=edit).status_code == 409
    alice.post(path + '/reply', json={'expected': message['id'], 'id': str(uuid4()), 'content': 'Please confirm.'}).raise_for_status()
    edited = alice.patch(path + '/memory', json=edit).json()['memory']
    assert 'quantity' not in edited and edited['destination']['origin'] == 'seller'
    assert alice.patch(path + '/memory', json=edit).status_code == 409
    assert alice.patch(path + '/memory', json={'revision': 2, 'values': {'price': '5'}}).status_code == 422
    advance(31 * 86400)
    reopened = buyer_window(alice, path.split('/')[-1])
    with temp_db.get_conn() as conn:
        conn.execute("UPDATE sales_demo_inventory SET reserved=20 WHERE sku='AX-17'")
    for number in range(14):
        reopened.post(SIM + '/buyer/messages', json=inbound(f'follow-up {number}')).raise_for_status()
    advance(5)
    assert inquiry.process_next()
    assert requests[2][0]['prior_buyer_preferences']['destination'] == 'Texas'
    assert requests[3]['prior_buyer_preferences']['sku'] == 'AX-17'
    assert '可售 12 件' in requests[3]['evidence'][0]['text']
    assert len(requests[2]) == 20 and sum(item['current_batch'] for item in requests[2]) == 14
    assert alice.get(path).json()['memory']['destination']['value'] == 'Texas'
    reopened.post(SIM + '/buyer/messages', json=inbound('When can you ship?')).raise_for_status()
    advance(5)
    assert inquiry.process_next()
    assert len(requests[4]) == 13 and requests[4][0]['prior_buyer_preferences']['vehicle'] == '2020 Ford Ranger'
    assert all('Ranger' not in entry['content'] for entry in requests[4])


def test_max_wait_and_independent_buyers(employees, monkeypatch, advance):
    alice, _ = employees
    first, second = buyer_window(alice), buyer_window(alice)
    groups = []
    monkeypatch.setattr(inquiry, 'get_model_profile_config', lambda *_: {'model': 'fake', 'apiKey': 'fixture'})

    def compose(conn, history, config, count, memory):
        groups.append([entry['content'] for entry in history])
        return {'text': 'OK'}

    monkeypatch.setattr(sales_assistant, 'compose', compose)
    for elapsed in range(20):
        if elapsed == 0:
            second.post(SIM + '/buyer/messages', json=inbound('other')).raise_for_status()
        first.post(SIM + '/buyer/messages', json=inbound(str(elapsed))).raise_for_status()
        assert inquiry.process_next() == (elapsed == 5)
        advance(1)
    assert inquiry.process_next() and not inquiry.process_next()
    assert groups == [['other'], [str(number) for number in range(20)]]


def test_dual_window_same_names_pagination_and_seller_offline(employees, monkeypatch, temp_db):
    alice, _ = employees
    buyer, another = buyer_window(alice), buyer_window(alice)
    buyer.post(SIM + '/buyer/messages', json=inbound()).raise_for_status()
    another.post(SIM + '/buyer/messages', json=inbound('other buyer')).raise_for_status()
    contacts = alice.get(SIM + '/inbox').json()['customers']
    assert len(contacts) == 2 and contacts[0]['thread'] != contacts[1]['thread']
    thread = contacts[1]['thread']
    with temp_db.get_conn() as conn:
        for index in range(55):
            seq = conn.execute("INSERT INTO inquiry_demo_posts(thread,id,role,content,created_at) VALUES (?,?,'customer',?,'2026-01-01') RETURNING seq", (thread, str(uuid4()), str(index))).fetchone()[0]
        conn.execute('UPDATE inquiry_demo_customers SET last_seq=? WHERE thread=?', (seq, thread))
    newest = buyer.get(SIM + '/buyer').json()
    assert newest['more'] and len(newest['items']) == 50
    older = buyer.get(SIM + '/buyer', params={'before': newest['items'][0]['seq']}).json()
    assert not older['more'] and len(older['items']) == 6
    assert len(another.get(SIM + '/buyer').json()['items']) == 1
    with temp_db.get_conn() as conn:
        conn.execute("UPDATE users SET enabled=0 WHERE id='alice'")
    assert buyer.post(SIM + '/buyer/messages', json=inbound()).status_code == 404
