import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.database import now_iso
from app.main import app
from tools.customer_service import service as svc

ROOT = '/api/support'


@pytest.mark.parametrize('newer_status', ['bot', 'closed'])
def test_status_filter_keeps_old_waiting_session_reachable(temp_db, newer_status):
    """Filtering must happen before the page limit, not in the browser."""
    with temp_db.get_conn() as conn:
        conn.execute("INSERT INTO support_sessions(id,customer,status,created_at,updated_at) VALUES (?,?,?,?,?)",
                     ('old-waiting', '等待接待的顾客', 'waiting', '2000-01-01', '2000-01-01'))
        conn.executemany("INSERT INTO support_sessions(id,customer,status,created_at,updated_at) VALUES (?,?,?,?,?)",
                         [(f'newer-{i}', f'新会话{i}', newer_status, now_iso(), now_iso()) for i in range(100)])
    response = TestClient(app).get(ROOT + '/overview', params={'status': 'waiting'})
    assert response.status_code == 200, response.text
    data = response.json()
    assert [s['id'] for s in data['sessions']] == ['old-waiting']
    assert data['waiting_count'] == data['sessions_total'] == 1
    assert data['status_filter'] == 'waiting' and not data['has_more']


def test_filtered_queue_paginates_without_losing_older_sessions(temp_db):
    ids = {f'waiting-{i}' for i in range(105)}
    with temp_db.get_conn() as conn:
        conn.executemany("INSERT INTO support_sessions(id,customer,status,created_at,updated_at) VALUES (?,?,?,?,?)",
                         [(sid, sid, 'waiting', now_iso(), now_iso()) for sid in sorted(ids)])
    client = TestClient(app)
    first = client.get(ROOT + '/overview', params={'status': 'waiting'}).json()
    second = client.get(ROOT + '/overview', params={'status': 'waiting', 'offset': first['page_size']}).json()
    first_ids = {s['id'] for s in first['sessions']}
    second_ids = {s['id'] for s in second['sessions']}
    assert len(first_ids) == 100 and len(second_ids) == 5
    assert not first_ids & second_ids and first_ids | second_ids == ids
    assert first['has_more'] and not second['has_more']
    assert first['sessions_total'] == second['sessions_total'] == 105
    assert second['offset'] == 100


@pytest.mark.parametrize('params', [{'status': 'unknown'}, {'offset': -1}])
def test_queue_rejects_invalid_filter_and_page(params):
    assert TestClient(app).get(ROOT + '/overview', params=params).status_code == 422


def setup(monkeypatch):
    from app.routers import customer_service as router
    monkeypatch.setattr(router, 'get_model_profile_config', lambda *_: {'apiKey': 'test-only', 'model': 'test-model'})
    monkeypatch.setattr(svc, 'generate_text', lambda *_, **__: json.dumps({'handoff': False, 'complete': True, 'score': .95, 'article_ids': ['shipping']}))
    client = TestClient(app)
    response = client.post(ROOT + '/sessions', json={'customer': '测试顾客'})
    assert response.status_code == 201
    return client, response.json()['id']


def send(client, sid, content='一般多久发货？', rid='request-001'):
    response = client.post(f'{ROOT}/sessions/{sid}/messages', json={'content': content, 'request_id': rid})
    assert response.status_code == 200, response.text
    return response.json()


def act(client, sid, state, action, content=''):
    return client.post(f'{ROOT}/sessions/{sid}/actions', json={'revision': state['revision'], 'action': action, 'content': content})


def test_seed_is_idempotent_and_independent(temp_db):
    with temp_db.get_conn() as conn:
        old = conn.execute('SELECT count(*) FROM knowledge_bases').fetchone()[0]
        svc.ensure_schema(conn)
        svc.ensure_schema(conn)
        assert conn.execute('SELECT count(*) FROM support_articles').fetchone()[0] == 11
        assert conn.execute('SELECT count(*) FROM knowledge_bases').fetchone()[0] == old


def test_auto_reply_uses_approved_text_and_persists(monkeypatch):
    client, sid = setup(monkeypatch)
    data = send(client, sid)
    assert data['status'] == 'bot' and not data['processing']
    assert [m['role'] for m in data['messages']] == ['customer', 'ai']
    answer = data['messages'][-1]
    assert answer['content'] == svc.ARTICLES[0][2]
    assert answer['evidence']['articles'][0]['version'] == 1
    assert answer['evidence']['model'] == 'test-model'
    assert 'test-only' not in json.dumps(data)
    assert client.get(f'{ROOT}/sessions/{sid}').json()['messages'] == data['messages']
    assert send(client, sid)['messages'] == data['messages']  # idempotent retry


@pytest.mark.parametrize('question', ['我要找人工客服', '人工', '我要投诉并要求赔偿', '重复扣款了', '杯子漏电了', '我的订单怎么还没发货？', '帮我退款', '查一下库存', '这个有货吗'])
def test_hard_rules_do_not_call_model(monkeypatch, question):
    client, sid = setup(monkeypatch)
    monkeypatch.setattr(svc, 'generate_text', lambda *_, **__: pytest.fail('hard rule called model'))
    data = send(client, sid, question)
    assert data['status'] == 'waiting' and data['reason']
    assert not any(m['role'] == 'ai' for m in data['messages'])


@pytest.mark.parametrize('question', ['退换货政策是什么？', '如何申请退换货？', '怎么申请退款？', '不需要人工，一般多久发货？', '不要转人工，杯子容量多少？'])
def test_general_policy_and_negated_human_request_not_hard_blocked(question):
    assert not svc.hard_reason(question)


@pytest.mark.parametrize('decision', [
    {}, [], {'handoff': False, 'complete': True, 'score': .84, 'article_ids': ['shipping']},
    {'handoff': False, 'complete': True, 'score': .99, 'article_ids': ['invented']},
    {'handoff': False, 'complete': False, 'score': .99, 'article_ids': ['shipping']},
    {'handoff': False, 'complete': True, 'score': True, 'article_ids': ['shipping']},
    {'handoff': False, 'complete': True, 'score': 1.1, 'article_ids': ['shipping']},
    {'handoff': False, 'complete': True, 'score': .99, 'article_ids': []},
    {'handoff': False, 'complete': True, 'score': .99, 'article_ids': ['shipping', 'shipping']},
    {'handoff': True, 'complete': True, 'score': .99, 'article_ids': ['shipping']},
])
def test_uncertain_invalid_and_incomplete_decisions_handoff(monkeypatch, decision):
    client, sid = setup(monkeypatch)
    monkeypatch.setattr(svc, 'generate_text', lambda *_, **__: json.dumps(decision))
    assert send(client, sid)['status'] == 'waiting'


def test_model_failure_keeps_customer_message_and_sanitizes_error(monkeypatch):
    client, sid = setup(monkeypatch)
    def fail(*_, **__):
        raise RuntimeError('secret-api-key-provider-body')
    monkeypatch.setattr(svc, 'generate_text', fail)
    data = send(client, sid)
    assert data['status'] == 'waiting' and data['messages'][0]['role'] == 'customer'
    assert 'secret-api' not in json.dumps(data)


def test_waiting_stays_human_and_resumes_only_explicitly(monkeypatch):
    client, sid = setup(monkeypatch)
    data = send(client, sid, '人工')
    data = send(client, sid, '一般多久发货？', 'request-002')
    assert data['status'] == 'waiting' and not any(m['role'] == 'ai' for m in data['messages'])
    assert act(client, sid, data, 'reply', '你好').status_code == 409
    claimed = act(client, sid, data, 'claim').json()
    assert act(client, sid, data, 'reply', '旧版本').status_code == 409
    replied = act(client, sid, claimed, 'reply', '我是人工客服，正在为您核实。').json()
    assert replied['messages'][-1]['role'] == 'human'
    resumed = act(client, sid, replied, 'resume').json()
    assert resumed['status'] == 'bot'
    assert send(client, sid, rid='request-003')['messages'][-1]['role'] == 'ai'


def test_human_claim_during_model_call_discards_late_ai_reply(monkeypatch):
    client, sid = setup(monkeypatch)
    def takeover(*_, **__):
        state = client.get(f'{ROOT}/sessions/{sid}').json()
        assert state['processing']
        assert act(client, sid, state, 'claim').status_code == 200
        return json.dumps({'handoff': False, 'complete': True, 'score': .99, 'article_ids': ['shipping']})
    monkeypatch.setattr(svc, 'generate_text', takeover)
    data = send(client, sid)
    assert data['status'] == 'human' and not any(m['role'] == 'ai' for m in data['messages'])


def test_second_inbound_blocked_while_model_pending(monkeypatch):
    client, sid = setup(monkeypatch)
    def pending(*_, **__):
        result = client.post(f'{ROOT}/sessions/{sid}/messages', json={'content': '第二条', 'request_id': 'request-002'})
        assert result.status_code == 409
        return '{}'
    monkeypatch.setattr(svc, 'generate_text', pending)
    assert len(send(client, sid)['messages']) == 2


def test_stale_pending_recovers_to_human(temp_db, monkeypatch):
    client, sid = setup(monkeypatch)
    with temp_db.get_conn() as conn:
        old = (datetime.fromisoformat(now_iso()) - timedelta(minutes=4)).isoformat()
        conn.execute('UPDATE support_sessions SET pending=?,pending_at=? WHERE id=?', ('stale', old, sid))
    data = client.get(f'{ROOT}/sessions/{sid}').json()
    assert data['status'] == 'waiting' and not data['processing']


def test_repeated_unsolved_feedback_triggers_handoff(monkeypatch):
    client, sid = setup(monkeypatch)
    assert send(client, sid, '你没回答我的问题')['status'] == 'bot'
    assert send(client, sid, '还是没有用，没解决', 'request-002')['status'] == 'waiting'


def test_closed_session_and_blank_inputs_rejected(monkeypatch):
    client, sid = setup(monkeypatch)
    state = client.get(f'{ROOT}/sessions/{sid}').json()
    state = act(client, sid, state, 'claim').json()
    assert act(client, sid, state, 'reply', '  ').status_code == 422
    assert act(client, sid, state, 'close').json()['status'] == 'closed'
    assert client.post(f'{ROOT}/sessions/{sid}/messages', json={'content': '你好', 'request_id': 'closed-01'}).status_code == 409
    assert client.post(ROOT + '/sessions', json={'customer': '  '}).status_code == 422


def test_missing_session_and_authentication(monkeypatch):
    client, _ = setup(monkeypatch)
    assert client.get(ROOT + '/sessions/missing').status_code == 404
    monkeypatch.setenv('ADMIN_TOKEN', 'test-secret')
    assert client.get(ROOT + '/overview').status_code == 401
    assert client.get(ROOT + '/overview', headers={'x-admin-token': 'test-secret'}).status_code == 200


def test_mixed_howto_does_not_bypass_order_rule():
    assert svc.hard_reason('我的订单发货了吗，另外如何申请退款？')
    assert svc.hard_reason('如何申请退款？现在帮我退款')


def test_idempotency_key_cannot_be_reused_for_different_message(monkeypatch):
    client, sid = setup(monkeypatch)
    send(client, sid)
    response = client.post(f'{ROOT}/sessions/{sid}/messages', json={'content': '另一个问题', 'request_id': 'request-001'})
    assert response.status_code == 409


def test_missing_model_and_quota_fallback(monkeypatch):
    from app.routers import customer_service as router
    client, sid = setup(monkeypatch)
    monkeypatch.setattr(router, 'get_model_profile_config', lambda *_: {})
    assert '尚未配置' in send(client, sid)['reason']
    client, sid = setup(monkeypatch)
    monkeypatch.setenv('CHAT_DAILY_REQUEST_LIMIT', '1')
    assert '额度' in send(client, sid)['reason']


def test_regular_chat_user_cannot_read_or_create_support_sessions(monkeypatch, temp_db):
    from app.auth import BOOTSTRAP_ADMIN_ID, create_session_token, hash_password
    monkeypatch.setenv('APP_SESSION_SECRET', 'test-session-secret')
    with temp_db.get_conn() as conn:
        conn.execute("UPDATE users SET role='user',password_hash=? WHERE id=?", (hash_password('test-password'), BOOTSTRAP_ADMIN_ID))
        row = conn.execute('SELECT * FROM users WHERE id=?', (BOOTSTRAP_ADMIN_ID,)).fetchone()
        token = create_session_token(row['id'], row['username'], row['role'], session_version=row['session_version'])
    client = TestClient(app)
    client.cookies.set('plan_session', token)
    assert client.get(ROOT + '/overview').status_code == 403
    assert client.post(ROOT + '/sessions', json={}).status_code == 403


def test_other_agent_cannot_reply_or_take_over_owned_session(monkeypatch, temp_db):
    client, sid = setup(monkeypatch)
    with temp_db.get_conn() as conn:
        conn.execute("UPDATE support_sessions SET status='human',owner='another-admin' WHERE id=?", (sid,))
    state = client.get(f'{ROOT}/sessions/{sid}').json()
    for action in ['claim', 'reply', 'resume', 'close']:
        assert act(client, sid, state, action, '越权回复').status_code == 409
