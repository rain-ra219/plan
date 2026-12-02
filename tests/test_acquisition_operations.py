"""Daily acquisition queues, cohort selection and bounded CSV exports."""
from __future__ import annotations

import csv
import io
import urllib.request

import pytest
from fastapi.testclient import TestClient

from app.database import get_conn
from app.main import app
from tools.acquisition import service as svc

ROOT = '/api/acquisition'
NOW = '2026-11-13T12:00:00+08:00'


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(svc, 'now_iso', lambda: NOW)
    def forbidden(*args, **kwargs):
        raise AssertionError('Operation tests must not call external services')
    monkeypatch.setattr(urllib.request, 'urlopen', forbidden)
    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', forbidden)
    return TestClient(app)


def checked(response):
    assert response.status_code == 200, response.text
    return response.json()


def seed(lid, *, inquiry_time='2026-11-01 23:30', platform='小红书', owner='', next_at=None,
         outcome='open', validity='pending', priority='unknown', sidecar=True, **fields):
    with get_conn() as conn:
        item = dict(id=lid, lead_key=lid, customer_id='customer-'+lid, inquiry_time=inquiry_time,
                    source_platform=platform, customer_name=fields.pop('customer_name', lid),
                    raw_content=fields.pop('raw_content', '客户主动咨询'), product_title='库存分析',
                    created_at=NOW, updated_at=NOW, **fields)
        keys = list(item)
        conn.execute(f"INSERT INTO leads ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})", list(item.values()))
        if sidecar:
            conn.execute('''INSERT INTO acquisition_lead_state(lead_id,owner,next_followup_at,outcome,validity,priority,updated_at)
                            VALUES (?,?,?,?,?,?,?)''', (lid, owner, next_at, outcome, validity, priority, NOW))


def csv_rows(response):
    assert response.status_code == 200, response.text
    assert response.content.startswith(b'\xef\xbb\xbf')
    return list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))))


def test_daily_queues_overlap_on_today_overdue_and_exclude_finished_leads(client):
    seed('older', next_at='2026-11-12T20:00:00+08:00', owner='甲')
    seed('today-early', next_at='2026-11-13T09:00:00+08:00', owner='甲')
    seed('today-later', next_at='2026-11-13T18:00:00+08:00', owner='乙')
    seed('tomorrow', next_at='2026-11-14T00:00:00+08:00', owner='甲')
    seed('closed', next_at='2026-11-13T10:00:00+08:00', outcome='lost')
    seed('won', next_at='2026-11-13T11:00:00+08:00', outcome='won')
    due = checked(client.get(ROOT+'/leads?stage=overdue'))
    today = checked(client.get(ROOT+'/leads?stage=today'))
    assert [row['id'] for row in due['items']] == ['older', 'today-early']
    assert [row['id'] for row in today['items']] == ['today-early', 'today-later']
    metrics = checked(client.get(ROOT+'/overview'))['metrics']
    assert metrics['today_count'] == today['total'] == 2
    assert metrics['overdue_count'] == due['total'] == 2
    assert [row['线索ID'] for row in csv_rows(client.get(ROOT+'/export.csv?stage=today'))] == ['today-early', 'today-later']


def test_missing_sidecar_defaults_to_open_unassigned_and_unscheduled(client):
    seed('legacy-without-state', sidecar=False)
    seed('assigned-no-plan', owner='甲')
    seed('closed-missing-fields', outcome='lost')
    unassigned = checked(client.get(ROOT+'/leads?stage=unassigned'))
    unscheduled = checked(client.get(ROOT+'/leads?stage=unscheduled'))
    assert [row['id'] for row in unassigned['items']] == ['legacy-without-state']
    assert {row['id'] for row in unscheduled['items']} == {'legacy-without-state', 'assigned-no-plan'}
    metrics = checked(client.get(ROOT+'/overview'))['metrics']
    assert metrics['unassigned_count'] == 1 and metrics['unscheduled_count'] == 2


def test_cohort_by_inquiry_shanghai_day_not_creation_or_utc_day(client):
    seed('before', inquiry_time='2026-10-31T15:59:59Z')
    seed('start', inquiry_time='2026-10-31T16:00:00Z')
    seed('end', inquiry_time='2026-11-01T15:59:59.999999Z')
    seed('after', inquiry_time='2026-11-01T16:00:00Z')
    seed('legacy', inquiry_time='2026-11-01 23:30:00')
    seed('slash', inquiry_time='2026/11/01 23:59')
    seed('date-only', inquiry_time='2026-11-01')
    seed('invalid-date', inquiry_time='坏日期')
    params = {'date_from': '2026-11-01', 'date_to': '2026-11-01'}
    page = checked(client.get(ROOT+'/leads', params=params))
    assert {row['id'] for row in page['items']} == {'start', 'end', 'legacy', 'slash', 'date-only'}
    overview = checked(client.get(ROOT+'/overview', params=params))
    assert overview['metrics']['leads_total'] == page['total'] == 5
    assert overview['scope'] == dict(date_from='2026-11-01', date_to='2026-11-01', source_platform='',
                                     timezone='Asia/Shanghai', basis='inquiry_time')
    assert len(csv_rows(client.get(ROOT+'/export.csv', params=params))) == 5
    assert checked(client.get(ROOT+'/leads'))['total'] == 8


@pytest.mark.parametrize('params', [dict(date_from='2026-02-30'), dict(date_to='2026/11/01'),
    dict(date_from='2026-11-02', date_to='2026-11-01'), dict(date_from=''), dict(date_from='20261101')])
def test_invalid_and_reversed_dates_rejected_consistently(client, params):
    for endpoint in ('/overview', '/leads', '/export.csv'):
        response = client.get(ROOT+endpoint, params=params)
        assert response.status_code == 422, response.text


def test_channel_options_remain_global_and_owner_matches_exactly(client):
    seed('xhs-a', owner='甲')
    seed('dy-a', owner='甲', platform='抖音')
    seed('xhs-b', owner='乙')
    params = dict(source_platform='小红书', owner='甲', date_from='2026-11-01', date_to='2026-11-01')
    page = checked(client.get(ROOT+'/leads', params=params))
    assert [row['id'] for row in page['items']] == ['xhs-a']
    assert [row['线索ID'] for row in csv_rows(client.get(ROOT+'/export.csv', params=params))] == ['xhs-a']
    assert checked(client.get(ROOT+'/leads', params={'owner': '甲 '}))['total'] == 0
    overview = checked(client.get(ROOT+'/overview', params={'source_platform': '小红书'}))
    assert set(overview['platforms']) == {'小红书', '抖音'}
    assert overview['metrics']['leads_total'] == 2
    assert checked(client.get(ROOT+'/leads?owner='))['total'] == 3


def test_export_uses_all_filtered_rows_and_safe_headers(client):
    for index in range(31):
        seed('lead-'+str(index), owner='甲', validity='valid', priority='high')
    params = dict(owner='甲', validity='valid', priority='high')
    page = checked(client.get(ROOT+'/leads', params={**params, 'limit': 2, 'offset': 10}))
    response = client.get(ROOT+'/export.csv', params=params)
    rows = csv_rows(response)
    assert len(page['items']) == 2 and len(rows) == page['total'] == 31
    assert response.headers['content-disposition'] == 'attachment; filename="acquisition-leads.csv"'
    assert 'text/csv' in response.headers['content-type']
    assert response.headers['cache-control'] == 'no-store'
    assert set(rows[0]) == {label for _, label in svc.EXPORT_FIELDS}


@pytest.mark.parametrize('formula', ['=HYPERLINK("x")', '+SUM(1,2)', '-1+2', '@SUM(1)', '  =1+1', '\t=1+1', '\r\n+1', '\ufeff \ufeff=1+1'])
def test_export_neutralizes_formula_cells_and_preserves_text(client, formula):
    seed('unsafe', customer_name=formula, raw_content=formula)
    row = csv_rows(client.get(ROOT+'/export.csv'))[0]
    assert row['客户名称'] == "'"+formula
    assert row['咨询原文'] == "'"+formula


def test_export_does_not_change_safe_comma_quote_or_multiline_text(client):
    seed('safe', raw_content='报价范围待确认，先核对"报表"\n保留原文')
    row = csv_rows(client.get(ROOT+'/export.csv'))[0]
    assert row['咨询原文'] == '报价范围待确认，先核对"报表"\n保留原文'


def test_export_keeps_filter_and_field_values_on_one_read_snapshot(client, monkeypatch):
    seed('concurrent', owner='甲')
    original = svc.get_lead
    changed = []
    def change_after_id_query(conn, lid, **kwargs):
        if not changed:
            changed.append(True)
            with get_conn() as other:
                other.execute("UPDATE acquisition_lead_state SET owner='乙' WHERE lead_id=?", (lid,))
        return original(conn, lid, **kwargs)
    monkeypatch.setattr(svc, 'get_lead', change_after_id_query)
    exported = csv_rows(client.get(ROOT+'/export.csv?owner=甲'))
    assert len(exported) == 1 and exported[0]['负责人'] == '甲'
    assert checked(client.get(ROOT+'/leads?owner=乙'))['total'] == 1


def test_export_limit_checks_real_row_count_before_materializing(client):
    with get_conn() as conn:
        rows = [(f'id-{i}', f'key-{i}', 'customer', '2026-11-01 10:00', '大渠道', NOW, NOW) for i in range(10001)]
        conn.executemany('''INSERT INTO leads(id,lead_key,customer_id,inquiry_time,source_platform,created_at,updated_at)
                            VALUES (?,?,?,?,?,?,?)''', rows)
    response = client.get(ROOT+'/export.csv')
    assert response.status_code == 422 and '10000' in response.text
    # Filters can shrink the cohort to a downloadable empty file with only headers.
    assert csv_rows(client.get(ROOT+'/export.csv?source_platform=其他渠道')) == []


def test_export_requires_admin_authentication(client, monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'synthetic-admin')
    monkeypatch.setenv('ALLOW_LOCAL_NO_AUTH', 'false')
    assert client.get(ROOT+'/export.csv').status_code == 401
    assert client.get(ROOT+'/export.csv', headers={'x-admin-token': 'synthetic-admin'}).status_code == 200
    from app import main
    monkeypatch.setattr(main, 'get_session_user', lambda *args: dict(id='reader', role='user', username='reader'))
    assert client.get(ROOT+'/export.csv').status_code == 403


def test_missing_linked_order_still_needs_review_in_overview(client):
    seed('missing-order', outcome='won')
    with get_conn() as conn:
        # Model a restored older DB with a dangling historical order reference;
        # SQLite normally prevents producing this state through the application.
        conn.execute('PRAGMA foreign_keys=OFF')
        conn.execute("UPDATE acquisition_lead_state SET order_id='missing-order-id' WHERE lead_id='missing-order'")
    detail = checked(client.get(ROOT+'/leads/missing-order'))
    overview = checked(client.get(ROOT+'/overview'))
    assert detail['order_requires_review'] is True
    assert overview['metrics']['order_review_total'] == 1 and overview['metrics']['won_total'] == 0
