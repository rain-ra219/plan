"""Acquisition acceptance against disposable SQLite; never send or publish anything."""
from __future__ import annotations

import urllib.request
import uuid

import pytest
from fastapi.testclient import TestClient

from app.database import get_conn
from app.main import app
from tools.acquisition import analysis, service as svc

ROOT = '/api/acquisition'


@pytest.fixture
def client(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Acquisition acceptance must not call external services')
    monkeypatch.setattr(urllib.request, 'urlopen', forbidden)
    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', forbidden)
    return TestClient(app)  # No lifespan: no background workers.


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def inquiry(client, **changes):
    payload = dict(request_id=uuid.uuid4().hex, customer_name='合成客户', source_platform='自有账号咨询',
                   inquiry_time='2026-11-01T10:30:00+08:00', product_title='库存分析工具',
                   raw_content='我们有300个SKU，想导入订单和库存表试用，怎么收费？')
    payload.update(changes)
    return checked(client.post(ROOT+'/inquiries', json=payload), 201)


def content(client, published=False):
    item = checked(client.post(ROOT+'/contents', json=dict(title='合成内容：库存核查', body='介绍报表导入和人工核查流程。',
                   target_customer='小商家', product='库存分析工具', platform='小红书', topic='库存风险')), 201)
    if published:
        item = checked(client.patch(ROOT+'/contents/'+item['id'], json={'revision': item['revision'], 'status': 'reviewed'}))
        item = checked(client.patch(ROOT+'/contents/'+item['id'], json=dict(revision=item['revision'], status='published',
                    published_url='https://www.xiaohongshu.com/explore/'+uuid.uuid4().hex)))
    return item


def patch(client, lead, **changes):
    return checked(client.patch(ROOT+'/leads/'+lead['id'], json=dict(revision=lead['revision'], **changes)))


def get(client, lid):
    return checked(client.get(ROOT+'/leads/'+lid))


def test_empty_has_no_fabricated_customers_content_orders_or_conversion(client):
    data = checked(client.get(ROOT+'/overview'))
    assert data['contents'] == data['published_drafts'] == data['orders'] == []
    assert data['metrics']['leads_total'] == data['metrics']['won_total'] == 0
    assert data['metrics']['valid_rate'] is None
    assert data['model_ready'] is False
    assert data['demo_mode'] is False


def test_content_requires_separate_review_and_manual_https_link(client):
    item = content(client)
    assert client.patch(ROOT+'/contents/'+item['id'], json=dict(revision=1, status='published', published_url='https://www.xiaohongshu.com/explore/a')).status_code == 409
    item = checked(client.patch(ROOT+'/contents/'+item['id'], json=dict(revision=1, status='reviewed')))
    for link in ('', 'http://example.com/a', 'https://localhost/a', 'https://u:p@example.com/a'):
        assert client.patch(ROOT+'/contents/'+item['id'], json=dict(revision=item['revision'], status='published', published_url=link)).status_code == 422
    item = checked(client.patch(ROOT+'/contents/'+item['id'], json=dict(revision=item['revision'], status='published', published_url='https://www.xiaohongshu.com/explore/a')))
    assert item['status'] == 'published'
    assert checked(client.get(ROOT+'/overview'))['metrics']['published_total'] == 1
    assert client.patch(ROOT+'/contents/'+item['id'], json=dict(revision=item['revision'], body='悄悄改写历史')).status_code == 409


def test_content_edit_invalidates_review_and_stale_revision_conflicts(client):
    item = content(client)
    reviewed = checked(client.patch(ROOT+'/contents/'+item['id'], json=dict(revision=1, status='reviewed')))
    assert client.patch(ROOT+'/contents/'+item['id'], json=dict(revision=1, title='旧版本覆盖')).status_code == 409
    edited = checked(client.patch(ROOT+'/contents/'+item['id'], json=dict(revision=reviewed['revision'], body='更新的真实产品信息')))
    assert edited['status'] == 'draft'
    assert client.patch(ROOT+'/contents/'+item['id'], json=dict(revision=edited['revision'], status='published', published_url='https://example.com/a')).status_code == 409


def test_duplicate_published_link_rejected(client):
    first = content(client, published=True)
    other = content(client)
    other = checked(client.patch(ROOT+'/contents/'+other['id'], json=dict(revision=other['revision'], status='reviewed')))
    response = client.patch(ROOT+'/contents/'+other['id'], json=dict(revision=other['revision'], status='published', published_url=first['published_url']))
    assert response.status_code == 409


def test_existing_personal_shop_approved_draft_reused_but_stale_rejected(client):
    product = checked(client.post('/api/personal-shop/products', json={'name': '合成试款杯'}), 201)
    draft = checked(client.post('/api/personal-shop/products/'+product['id']+'/drafts', json={'kind': 'note', 'mode': 'template'}), 201)
    # Real personal-shop API uses "approved", not acquisition's "reviewed".
    approved = checked(client.put('/api/personal-shop/drafts/'+draft['id'], json={'status': 'approved'}))
    assert approved['status'] == 'approved'
    assert checked(client.get(ROOT+'/overview'))['published_drafts'][0]['id'] == draft['id']
    reused = checked(client.post(ROOT+'/contents', json={'source_draft_id': draft['id']}), 201)
    assert reused['body'] == draft['body'] and reused['product'] == product['name']
    assert reused['status'] == 'draft'
    checked(client.put('/api/personal-shop/products/'+product['id'], json={'facts': '新核实的资料'}))
    assert checked(client.get(ROOT+'/overview'))['published_drafts'] == []
    assert client.post(ROOT+'/contents', json={'source_draft_id': draft['id']}).status_code == 409


def test_inquiry_retries_and_natural_duplicates_preserve_manual_work(client):
    first = inquiry(client, request_id='same-submit')
    assert first['duplicate'] is False
    changed = patch(client, first, owner='张三', summary='人工核实过的需求')
    same = inquiry(client, request_id='same-submit')
    duplicate = inquiry(client, request_id='another-submit')
    assert same['id'] == duplicate['id'] == first['id']
    assert same['duplicate'] is duplicate['duplicate'] is True
    assert duplicate['summary'] == '人工核实过的需求'
    assert duplicate['revision'] == changed['revision']
    assert checked(client.get(ROOT+'/overview'))['metrics']['leads_total'] == 1
    bad = dict(request_id='same-submit', customer_name='合成客户', source_platform='自有账号咨询',
               inquiry_time='2026-11-01T10:30:00+08:00', product_title='库存分析工具', raw_content='不同内容')
    assert client.post(ROOT+'/inquiries', json=bad).status_code == 409


def test_invalid_inquiry_source_rolls_back_lead_customer_and_request(client):
    response = client.post(ROOT+'/inquiries', json=dict(request_id='bad', customer_name='甲', source_platform='小红书',
                           inquiry_time='2026-11-01T10:30:00+08:00', raw_content='想试用',
                           source_content_id='missing', source_confirmation='confirmed', source_note='客户确认'))
    assert response.status_code == 404
    with get_conn() as conn:
        assert conn.execute('SELECT count(*) FROM leads').fetchone()[0] == 0
        assert conn.execute('SELECT count(*) FROM customers').fetchone()[0] == 0
        assert conn.execute('SELECT count(*) FROM acquisition_inquiry_requests').fetchone()[0] == 0


def test_attribution_requires_published_source_and_human_evidence(client):
    lead, draft = inquiry(client), content(client)
    for changes in (dict(source_content_id=draft['id'], source_confirmation='pending'),
                    dict(source_confirmation='confirmed', source_note='客户自述'),
                    dict(source_content_id=draft['id'])):
        assert client.patch(ROOT+'/leads/'+lead['id'], json=dict(revision=lead['revision'], **changes)).status_code == 422
    published = content(client, published=True)
    assert client.patch(ROOT+'/leads/'+lead['id'], json=dict(revision=lead['revision'], source_content_id=published['id'], source_confirmation='confirmed')).status_code == 422
    lead = patch(client, lead, source_content_id=published['id'], source_confirmation='confirmed', source_note='客户在该内容入口提交咨询，人工核实')
    stats = next(c for c in checked(client.get(ROOT+'/overview'))['contents'] if c['id'] == published['id'])
    assert stats['leads_count'] == 1
    lead = patch(client, lead, source_content_id=None, source_confirmation='unknown', source_note='原关联有误，待查')
    stats = next(c for c in checked(client.get(ROOT+'/overview'))['contents'] if c['id'] == published['id'])
    assert stats['leads_count'] == 0
    assert lead['source_content_id'] is None


def test_manual_fields_do_not_modify_raw_lead_and_revision_prevents_lost_updates(client):
    lead = inquiry(client)
    updated = patch(client, lead, summary='人工摘要', owner='张三', priority='high', validity='valid', valid_reason='明确业务场景')
    assert updated['raw_content'] == lead['raw_content']
    assert updated['audit'][0]['changes']['owner']['after'] == '张三'
    assert client.patch(ROOT+'/leads/'+lead['id'], json=dict(revision=lead['revision'], owner='李四')).status_code == 409
    assert client.patch(ROOT+'/leads/'+lead['id'], json=dict(revision=updated['revision'], raw_content='改原文')).status_code == 422
    assert get(client, lead['id'])['owner'] == '张三'


def test_followup_requires_owner_keeps_history_and_normalizes_time(client):
    lead = inquiry(client)
    assert client.post(ROOT+'/leads/'+lead['id']+'/followups', json=dict(revision=lead['revision'], note='准备联系')).status_code == 422
    lead = patch(client, lead, owner='张三')
    url = ROOT+'/leads/'+lead['id']+'/followups'
    payload = dict(revision=lead['revision'], note='已确认报表字段', occurred_at='2026-11-02T01:00:00Z', next_followup_at='2026-11-03T01:00:00Z')
    updated = checked(client.post(url, json=payload), 201)
    assert updated['next_followup_at'] == '2026-11-03T09:00:00+08:00'
    assert updated['followups'][0]['occurred_at'] == '2026-11-02T09:00:00+08:00'
    assert updated['followups'][0]['actor']
    assert client.post(url, json=payload).status_code == 409
    assert len(get(client, lead['id'])['followups']) == 1
    assert checked(client.get(ROOT+'/overview'))['metrics']['overdue_count'] == 1
    result = patch(client, updated, outcome='lost', outcome_note='当前无预算', next_followup_at=None)
    assert len(result['followups']) == 1 and result['is_overdue'] is False
    assert client.post(url, json=dict(revision=result['revision'], note='结束后追加')).status_code == 409


@pytest.mark.parametrize('changes', [dict(next_followup_at='2026-11-04T10:00:00'),
    dict(owner=None), dict(validity='valid'), dict(outcome='lost'), dict(outcome='won'),
    dict(source_confirmation='confirmed'), dict(priority='hot'), dict(revision=True)])
def test_invalid_edits_are_rejected_without_side_effect(client, changes):
    lead = inquiry(client)
    data = dict(revision=lead['revision'])
    data.update(changes)
    assert client.patch(ROOT+'/leads/'+lead['id'], json=data).status_code == 422
    assert get(client, lead['id'])['revision'] == lead['revision']


def test_manual_deal_deduplicates_case_insensitively_and_unknown_source_separate(client):
    first = inquiry(client)
    second = inquiry(client, customer_name='另一个客户')
    first = patch(client, first, validity='valid', valid_reason='已人工确认', outcome='won', outcome_note='已收到付款凭证', deal_reference='DEAL-123')
    response = client.patch(ROOT+'/leads/'+second['id'], json=dict(revision=second['revision'], validity='valid', valid_reason='已确认',
                           outcome='won', outcome_note='另一条归因', deal_reference='deal-123'))
    assert response.status_code == 409
    assert get(client, second['id'])['outcome'] == 'open'
    metrics = checked(client.get(ROOT+'/overview'))['metrics']
    assert metrics['won_total'] == metrics['unknown_source_won'] == 1
    assert metrics['confirmed_source_won'] == 0
    assert metrics['valid_rate'] == 0.5


def personal_order(client, **changes):
    product = checked(client.post('/api/personal-shop/products', json={'name': '测试商品'}), 201)
    payload = dict(order_no='ORDER-'+uuid.uuid4().hex[:12], quantity=1, paid_amount='99.00',
                   status='completed', ordered_on='2026-11-01')
    payload.update(changes)
    return checked(client.post('/api/personal-shop/products/'+product['id']+'/orders', json=payload), 201)


def test_order_link_is_unique_and_later_refund_requires_review(client):
    order = personal_order(client)
    source = content(client, published=True)
    lead = inquiry(client)
    lead = patch(client, lead, validity='valid', valid_reason='实际采用', source_content_id=source['id'], source_confirmation='confirmed',
                 source_note='客户确认来源', outcome='won', outcome_note='核对订单', order_id=order['id'])
    assert lead['deal_reference'] == order['order_no']
    assert lead['order_requires_review'] is False
    other = inquiry(client, customer_name='第二个客户')
    assert client.patch(ROOT+'/leads/'+other['id'], json=dict(revision=other['revision'], validity='valid', valid_reason='已确认',
                        outcome='won', outcome_note='核对', order_id=order['id'])).status_code == 409
    assert client.patch(ROOT+'/leads/'+other['id'], json=dict(revision=other['revision'], validity='valid', valid_reason='已确认',
                        outcome='won', outcome_note='试图用编号重复', deal_reference=order['order_no'])).status_code == 422
    assert checked(client.get(ROOT+'/overview'))['metrics']['confirmed_source_won'] == 1
    checked(client.put('/api/personal-shop/orders/'+order['id'], json={'refund_amount': '99.00'}))
    assert get(client, lead['id'])['order_requires_review'] is True
    after = checked(client.get(ROOT+'/overview'))
    assert after['metrics']['won_total'] == after['metrics']['confirmed_source_won'] == 0
    assert after['metrics']['order_review_total'] == 1
    assert next(c for c in after['contents'] if c['id'] == source['id'])['won_count'] == 0


@pytest.mark.parametrize('changes', [{'status': 'pending'}, {'status': 'cancelled'}, {'refund_amount': '99.00'}])
def test_unpaid_cancelled_or_refunded_order_cannot_confirm_win(client, changes):
    order = personal_order(client, **changes)
    lead = inquiry(client)
    response = client.patch(ROOT+'/leads/'+lead['id'], json=dict(revision=lead['revision'], validity='valid', valid_reason='人工确认',
                            outcome='won', outcome_note='核对', order_id=order['id']))
    assert response.status_code == 422


def test_existing_imported_leads_visible_with_server_filters_before_pagination(client):
    for index in range(5):
        inquiry(client, customer_name=f'客户{index}', raw_content='咨询%_' if index == 0 else f'普通咨询{index}')
    with get_conn() as conn:
        # Simulate an existing CSV-imported record without acquisition sidecar.
        conn.execute("DELETE FROM acquisition_lead_state")
    page = checked(client.get(ROOT+'/leads?limit=2'))
    assert page['total'] == 5 and len(page['items']) == 2 and page['has_more'] is True
    assert all(l['revision'] == 0 for l in page['items'])
    found = checked(client.get(ROOT+'/leads', params={'q': '%_'}))
    assert found['total'] == 1
    item = patch(client, found['items'][0], validity='valid', valid_reason='明确需求', priority='high')
    filtered = checked(client.get(ROOT+'/leads?validity=valid&priority=high&limit=1'))
    assert filtered['total'] == 1 and filtered['items'][0]['id'] == item['id']
    assert checked(client.get(ROOT+'/leads?limit=2&offset=4'))['has_more'] is False
    assert client.get(ROOT+'/leads?offset=-1').status_code == 422
    assert client.get(ROOT+'/leads?stage=oops').status_code == 422


def test_rule_analysis_preserves_manual_judgment_and_records_evidence(client):
    lead = patch(client, inquiry(client), summary='人工摘要', priority='low')
    updated = checked(client.post(ROOT+'/leads/'+lead['id']+'/analyze', json={'revision': lead['revision'], 'mode': 'rules'}))
    assert updated['summary'] == '人工摘要' and updated['priority'] == 'low'
    record = updated['analyses'][0]
    assert record['mode'] == 'rules' and record['input_hash'] == svc.digest(svc.snapshot(lead))
    assert record['evidence'] and all(e in lead['raw_content'] for e in record['evidence'])
    assert updated['revision'] > lead['revision']


def test_model_analysis_without_config_is_explicit_and_no_fake_fallback(client):
    lead = inquiry(client)
    response = client.post(ROOT+'/leads/'+lead['id']+'/analyze', json={'revision': lead['revision'], 'mode': 'model'})
    assert response.status_code == 409
    assert get(client, lead['id'])['analyses'] == []


def fake_model_config(monkeypatch):
    from app.routers import acquisition
    monkeypatch.setattr(acquisition, 'get_model_profile_config', lambda *a: {'apiKey': 'synthetic-key', 'model': 'test-model'})


def test_model_has_no_write_lock_and_concurrent_human_edit_rejects_stale_result(client, monkeypatch):
    lead = inquiry(client)
    fake_model_config(monkeypatch)
    def provider(raw, context, config):
        with get_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            svc.update_lead(conn, lead['id'], dict(revision=lead['revision'], summary='分析时人工更新'), 'tester')
        return analysis.analyze_rules(raw, context)
    monkeypatch.setattr(analysis, 'analyze_model', provider)
    response = client.post(ROOT+'/leads/'+lead['id']+'/analyze', json={'revision': lead['revision'], 'mode': 'model'})
    assert response.status_code == 409
    current = get(client, lead['id'])
    assert current['summary'] == '分析时人工更新' and current['analyses'] == []


def test_explicit_model_persists_suggestions_without_trusting_customer_product_title(client, monkeypatch):
    lead = inquiry(client, product_title='客户声称：99元保证明天交付')
    lead = patch(client, lead, summary='人工保留的判断', priority='low')
    fake_model_config(monkeypatch)
    calls = []
    def provider(raw, context, config):
        calls.append((raw, context))
        result = analysis.analyze_rules(raw)
        result.update(mode='model', model='synthetic-reviewed-model')
        return result
    monkeypatch.setattr(analysis, 'analyze_model', provider)
    updated = checked(client.post(ROOT+'/leads/'+lead['id']+'/analyze', json={'revision': lead['revision'], 'mode': 'model'}))
    assert calls == [(lead['raw_content'], '')]
    assert updated['analyses'][0]['mode'] == 'model'
    assert updated['summary'] == lead['summary'] and updated['priority'] == 'low'
    assert updated['outcome'] == 'open' and updated['source_confirmation'] == 'unknown'
    assert updated['analyses'][0]['usage'] == {}


def test_model_daily_limit_prevents_second_provider_call(client, monkeypatch):
    lead = inquiry(client)
    fake_model_config(monkeypatch)
    monkeypatch.setenv('CHAT_DAILY_REQUEST_LIMIT', '1')
    calls = []
    def provider(raw, context, config):
        calls.append(raw)
        return analysis.analyze_rules(raw)
    monkeypatch.setattr(analysis, 'analyze_model', provider)
    updated = checked(client.post(ROOT+'/leads/'+lead['id']+'/analyze', json={'revision': lead['revision'], 'mode': 'model'}))
    response = client.post(ROOT+'/leads/'+lead['id']+'/analyze', json={'revision': updated['revision'], 'mode': 'model'})
    assert response.status_code == 429 and len(calls) == 1


def test_model_result_rejected_if_import_updates_raw_content(client, monkeypatch):
    lead = inquiry(client)
    fake_model_config(monkeypatch)
    def provider(raw, context, config):
        with get_conn() as conn:
            conn.execute('UPDATE leads SET raw_content=? WHERE id=?', ('模拟导入后的不同原文', lead['id']))
        return analysis.analyze_rules(raw, context)
    monkeypatch.setattr(analysis, 'analyze_model', provider)
    assert client.post(ROOT+'/leads/'+lead['id']+'/analyze', json={'revision': lead['revision'], 'mode': 'model'}).status_code == 409
    assert get(client, lead['id'])['analyses'] == []


def test_provider_error_does_not_leak_keys_or_modify_manual_fields(client, monkeypatch):
    lead = inquiry(client)
    fake_model_config(monkeypatch)
    def provider(*args):
        raise ValueError('synthetic-key sensitive provider response')
    monkeypatch.setattr(analysis, 'analyze_model', provider)
    response = client.post(ROOT+'/leads/'+lead['id']+'/analyze', json={'revision': lead['revision'], 'mode': 'model'})
    assert response.status_code == 502 and 'synthetic-key' not in response.text
    assert get(client, lead['id'])['analyses'] == []


def test_authentication_and_admin_role_required(client, monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'synthetic-admin')
    monkeypatch.setenv('ALLOW_LOCAL_NO_AUTH', 'false')
    assert client.get(ROOT+'/overview').status_code == 401
    assert client.get(ROOT+'/overview', headers={'x-admin-token': 'synthetic-admin'}).status_code == 200
    from app.main import app as application
    # Existing shared middleware also rejects ordinary authenticated users.
    from app import main
    monkeypatch.setattr(main, 'get_session_user', lambda *a: dict(id='reader', role='user', username='reader'))
    assert TestClient(application).get(ROOT+'/overview').status_code == 403


def test_startup_schema_additive_and_idempotent(client):
    from tools.acquisition.schema import ensure_schema
    lead = inquiry(client)
    with get_conn() as conn:
        ensure_schema(conn)
        ensure_schema(conn)
        raw = conn.execute('SELECT raw_content FROM leads WHERE id=?', (lead['id'],)).fetchone()[0]
        assert raw == lead['raw_content']


def test_detail_missing_and_invalid_inputs_return_bounded_errors(client):
    assert client.get(ROOT+'/leads/missing').status_code == 404
    assert client.patch(ROOT+'/contents/missing', json={'revision': 1, 'status': 'reviewed'}).status_code == 404
    assert client.post(ROOT+'/contents', json={'title': '标题', 'body': 'x'*12001}).status_code == 422
    assert client.post(ROOT+'/contents', json={'title': None, 'body': '正文'}).status_code == 422
    assert client.post(ROOT+'/contents', json={'title': '标题', 'body': ''}).status_code == 422
    assert client.post(ROOT+'/inquiries', json={'request_id': 'x'}).status_code == 422


def test_demo_mode_explicit_only_when_environment_enabled(client, monkeypatch):
    monkeypatch.setenv('PLAN_ACQUISITION_DEMO', 'true')
    assert checked(client.get(ROOT+'/overview'))['demo_mode'] is True
