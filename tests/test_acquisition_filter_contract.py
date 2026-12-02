"""Independent acceptance of acquisition filtering and export, with synthetic data."""
from __future__ import annotations

import csv
import io
import urllib.request
import uuid

import pytest
from fastapi.testclient import TestClient

from app.database import get_conn, now_iso
from app.main import app
from tools.acquisition import service as svc
from tools.lead_import.workflow import normalize_row


ROOT = '/api/acquisition'


@pytest.fixture
def client(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Filter/export acceptance must not call external services')
    monkeypatch.setattr(urllib.request, 'urlopen', forbidden)
    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', forbidden)
    return TestClient(app)  # No lifespan, workers, provider calls, or real data.


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def legacy_inquiry(client, *, when='2026-11-01 23:30', platform='自有账号咨询', **changes):
    # This is the existing CSV normalizer, which deliberately preserves source time text.
    row = dict(customer_name='合成客户-' + uuid.uuid4().hex[:8], source_platform=platform,
               inquiry_time=when, product_title='库存分析服务', raw_content='希望了解报表导入。')
    row.update(changes)
    lead = normalize_row(row)
    with get_conn() as conn:
        keys = list(lead)
        current = now_iso()
        conn.execute(f"INSERT INTO leads ({','.join(keys)},created_at,updated_at) VALUES ({','.join('?' for _ in keys)},?,?)",
                     (*[lead[key] for key in keys], current, current))
    return checked(client.get(ROOT + '/leads/' + lead['id']))


def patch(client, lead, **values):
    return checked(client.patch(ROOT + '/leads/' + lead['id'], json=dict(revision=lead['revision'], **values)))


def published_content(client, title):
    content = checked(client.post(ROOT + '/contents', json=dict(
        title=title, body='已核对的演示内容。', target_customer='小商家', product='库存分析服务',
        platform='小红书', topic='库存管理')), 201)
    content = checked(client.patch(ROOT + '/contents/' + content['id'], json=dict(
        revision=content['revision'], status='reviewed')))
    return checked(client.patch(ROOT + '/contents/' + content['id'], json=dict(
        revision=content['revision'], status='published',
        published_url='https://www.xiaohongshu.com/explore/' + uuid.uuid4().hex)))


def export_rows(client, params=None):
    response = client.get(ROOT + '/export.csv', params=params)
    assert response.status_code == 200, response.text
    assert response.headers['content-type'].startswith('text/csv')
    assert response.content.startswith(b'\xef\xbb\xbf')
    return list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))))


def test_shanghai_cohort_matches_list_overview_and_export_across_legacy_and_utc_dates(client):
    expected = set()
    samples = [
        ('2026-10-31T15:59:59Z', False),
        ('2026-10-31T16:00:00Z', True),
        ('2026-11-01T15:59:59Z', True),
        ('2026-11-01T16:00:00Z', False),
        ('2026-11-01T23:59:59+08:00', True),
        ('2026-11-01T18:00:00-05:00', False),
        ('2026-11-01 23:30', True),
        ('2026/11/01 23:30', True),
        ('2026-11-01', True),
        ('2026-11-02 00:00', False),
        ('日期未记录', False),
    ]
    for when, included in samples:
        lead = legacy_inquiry(client, when=when)
        if included:
            expected.add(lead['id'])
    params = dict(date_from='2026-11-01', date_to='2026-11-01', source_platform='自有账号咨询')
    page = checked(client.get(ROOT + '/leads', params=dict(params, limit=100)))
    assert {row['id'] for row in page['items']} == expected
    assert page['total'] == len(expected)
    overview = checked(client.get(ROOT + '/overview', params=params))
    assert overview['metrics']['leads_total'] == len(expected)
    assert {row['线索ID'] for row in export_rows(client, params)} == expected
    # Invalid legacy dates remain available without a date filter; they are not guessed as today.
    assert checked(client.get(ROOT + '/leads'))['total'] == len(samples)


def test_cohort_filters_counts_but_keeps_zero_result_content_available(client):
    content = published_content(client, '有询盘的内容')
    zero = published_content(client, '本周期没有询盘的内容')
    in_cohort = legacy_inquiry(client, when='2026-11-01 23:30', platform='小红书私信')
    in_cohort = patch(client, in_cohort, source_content_id=content['id'], source_confirmation='confirmed',
                      source_note='客户明确提到此笔记链接', validity='valid', valid_reason='人工核对了明确需求')
    out_of_date = legacy_inquiry(client, when='2026-10-31 23:30', platform='小红书私信')
    patch(client, out_of_date, source_content_id=content['id'], source_confirmation='confirmed', source_note='旧咨询的笔记链接')
    another_platform = legacy_inquiry(client, when='2026-11-01 10:00', platform='官网表单')
    patch(client, another_platform, source_content_id=content['id'], source_confirmation='confirmed', source_note='人工确认来源')
    params = dict(date_from='2026-11-01', date_to='2026-11-01', source_platform='小红书私信')
    overview = checked(client.get(ROOT + '/overview', params=params))
    assert overview['metrics']['leads_total'] == overview['metrics']['valid_total'] == 1
    by_id = {row['id']: row for row in overview['contents']}
    assert set(by_id) == {content['id'], zero['id']}
    assert by_id[content['id']]['leads_count'] == by_id[content['id']]['valid_count'] == 1
    assert by_id[zero['id']]['leads_count'] == by_id[zero['id']]['valid_count'] == by_id[zero['id']]['won_count'] == 0
    empty = checked(client.get(ROOT + '/overview', params=dict(date_from='2025-01-01', date_to='2025-01-02')))
    assert empty['metrics']['leads_total'] == 0
    assert empty['metrics']['valid_rate'] is None
    assert {row['id'] for row in empty['contents']} == {content['id'], zero['id']}


def test_export_includes_all_filtered_rows_not_only_the_current_page(client):
    expected = set()
    for index in range(4):
        lead = legacy_inquiry(client, raw_content=f'目标咨询-{index}', platform='小红书私信')
        lead = patch(client, lead, owner='合成负责人', validity='valid', valid_reason='明确场景', priority='high')
        expected.add(lead['id'])
    other_owner = legacy_inquiry(client, platform='小红书私信')
    patch(client, other_owner, owner='另一个人', validity='valid', valid_reason='明确场景', priority='high')
    other_platform = legacy_inquiry(client, platform='官网表单')
    patch(client, other_platform, owner='合成负责人', validity='valid', valid_reason='明确场景', priority='high')
    params = dict(date_from='2026-11-01', date_to='2026-11-01', source_platform='小红书私信',
                  owner='合成负责人', stage='open', validity='valid', priority='high')
    page = checked(client.get(ROOT + '/leads', params=dict(params, limit=1, offset=1)))
    assert page['total'] == 4 and len(page['items']) == 1 and page['has_more']
    exported = export_rows(client, params)
    assert len(exported) == page['total']
    assert {row['线索ID'] for row in exported} == expected
    assert {row['负责人'] for row in exported} == {'合成负责人'}


def test_followup_queues_respect_shanghai_today_and_exclude_closed_leads(client, monkeypatch):
    monkeypatch.setattr(svc, 'now_iso', lambda: '2026-11-13T12:00:00+08:00')
    past_day = patch(client, legacy_inquiry(client), owner='负责人', next_followup_at='2026-11-12T23:00:00+08:00')
    past_today = patch(client, legacy_inquiry(client), owner='负责人', next_followup_at='2026-11-13T01:00:00+08:00')
    later_today = patch(client, legacy_inquiry(client), owner='负责人', next_followup_at='2026-11-13T15:00:00+08:00')
    scheduled_tomorrow = patch(client, legacy_inquiry(client), owner='负责人', next_followup_at='2026-11-14T01:00:00+08:00')
    unscheduled = patch(client, legacy_inquiry(client), owner='负责人')
    unassigned = legacy_inquiry(client)
    closed = patch(client, legacy_inquiry(client), outcome='lost', outcome_note='人工确认当前无需求')
    def ids(stage):
        return {row['id'] for row in checked(client.get(ROOT + '/leads', params=dict(stage=stage)))['items']}
    assert ids('today') == {past_today['id'], later_today['id']}
    assert ids('overdue') == {past_day['id'], past_today['id']}
    assert ids('unassigned') == {unassigned['id']}
    assert ids('unscheduled') == {unscheduled['id'], unassigned['id']}
    assert scheduled_tomorrow['id'] not in ids('today')
    assert closed['id'] not in ids('unassigned') | ids('unscheduled') | ids('overdue') | ids('today')


def test_csv_quotes_multiline_text_and_neutralizes_formula_prefixes(client):
    original = ['=SUM(1,2)', '+cmd', '-1+1', '@SUM(A1)', '   =SUM(3,4)', '\t=1+1', '\n@SUM(A1)', '正常说明，含逗号\n第二行']
    expected = {}
    for raw in original:
        # CSV normalization strips leading whitespace; preserve the imported text for export's independent contract.
        lead = legacy_inquiry(client, customer_name='=合成客户-' + uuid.uuid4().hex[:8], raw_content=raw,
                              platform='+合成来源', product_title='-合成商品')
        with get_conn() as conn:
            conn.execute('UPDATE leads SET raw_content=? WHERE id=?', (raw, lead['id']))
        expected[lead['id']] = raw
    rows = export_rows(client)
    assert len(rows) == len(original)
    for row in rows:
        raw = expected[row['线索ID']]
        for key in ('客户名称', '来源平台', '商品'):
            assert row[key].startswith("'"), (key, row[key])
        if raw.lstrip()[0] in '=+-@':
            assert row['咨询原文'] == "'" + raw
        else:
            assert row['咨询原文'] == raw


def test_export_remains_protected_for_unauthenticated_and_non_admin_users(client, monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'synthetic-filter-admin')
    monkeypatch.setenv('ALLOW_LOCAL_NO_AUTH', 'false')
    assert client.get(ROOT + '/export.csv').status_code == 401
    assert client.get(ROOT + '/export.csv', headers={'x-admin-token': 'synthetic-filter-admin'}).status_code == 200
    from app import main
    monkeypatch.setattr(main, 'get_session_user', lambda *args: dict(id='reader', role='user', username='reader'))
    assert client.get(ROOT + '/export.csv').status_code == 403


@pytest.mark.parametrize('params', [
    {'date_from': '2026-02-30'}, {'date_to': 'not-a-date'},
    {'date_from': '2026-11-02', 'date_to': '2026-11-01'},
])
def test_invalid_date_ranges_are_rejected_by_every_cohort_endpoint(client, params):
    for path in ('/overview', '/leads', '/export.csv'):
        response = client.get(ROOT + path, params=params)
        assert response.status_code == 422, (path, response.status_code, response.text)
