"""Verify the acquisition workflow using synthetic data and an isolated database.

Runs in-process HTTP requests. No .env, workers, live model, posting or remote sync.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'docs/validation/2026-11-13-acquisition-workflow.json')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='plan-acquisition-check-') as scratch:
        os.environ.update(
            ALLOW_LOCAL_NO_AUTH='true', APP_SESSION_SECRET='', APP_LOGIN_PASSWORD_HASH='', ADMIN_TOKEN='',
            PLAN_DATA_DIR=str(Path(scratch) / 'data'), PLAN_STORAGE_DIR=str(Path(scratch) / 'storage'),
            PLAN_ACQUISITION_DEMO='true',
        )
        sys.path.insert(0, str(ROOT / 'backend'))
        from fastapi.testclient import TestClient
        from app.database import init_db
        from app.main import app
        from tools.acquisition import analysis

        def no_model(*_args, **_kwargs):
            raise AssertionError('This acceptance must not call any model.')

        analysis.generate_text = no_model

        @asynccontextmanager
        async def lifespan(_):
            yield

        app.router.lifespan_context = lifespan
        init_db()
        checks = []
        with TestClient(app) as client:
            def call(label, method, path, payload=None, expected=200):
                response = client.request(method, path, json=payload)
                assert response.status_code == expected, f'{label}: HTTP {response.status_code}: {response.text[:500]}'
                checks.append({'action': label, 'http_status': response.status_code, 'result': 'passed'})
                return response.json()

            now = datetime.now(ZoneInfo('Asia/Shanghai')).replace(microsecond=0)
            content = call('Create a content record', 'POST', '/api/acquisition/contents', {
                'title': '合成验收：库存报表核查', 'body': '演示工作台按导入报表计算库存风险，并由人工核查。',
                'target_customer': '使用 Excel 的演示商家', 'product': '演示库存工作台',
                'platform': '小红书', 'topic': '报表与库存风险',
            }, expected=201)
            path = '/api/acquisition/contents/' + content['id']
            call('Publishing requires a prior review', 'PATCH', path, {
                'revision': content['revision'], 'status': 'published', 'published_url': 'https://example.com/demo/stock',
            }, expected=409)
            content = call('Record manual content review', 'PATCH', path, {'revision': content['revision'], 'status': 'reviewed'})
            content = call('Register a manually published URL', 'PATCH', path, {
                'revision': content['revision'], 'status': 'published', 'published_url': 'https://example.com/demo/stock',
            })
            payload = {
                'request_id': 'synthetic-acceptance-inquiry-001', 'customer_name': '合成客户甲',
                'source_platform': '小红书', 'inquiry_time': (now - timedelta(hours=2)).isoformat(),
                'product_title': '演示库存工作台', 'raw_content': '我们有三百个 SKU，可以先试用库存报表分析吗？怎么收费？',
                'source_content_id': content['id'], 'source_confirmation': 'confirmed',
                'source_note': '合成验收：模拟用户主动提供笔记链接，由人工确认。',
            }
            lead = call('Register an active inquiry', 'POST', '/api/acquisition/inquiries', payload, expected=201)
            replay = call('Retry the same inquiry without a duplicate', 'POST', '/api/acquisition/inquiries', payload, expected=201)
            assert replay['id'] == lead['id'] and replay['duplicate'] is True
            lead_path = '/api/acquisition/leads/' + lead['id']
            lead = call('Analyze through the explicit offline rules baseline', 'POST', lead_path + '/analyze', {
                'revision': lead['revision'], 'mode': 'rules',
            })
            assert lead['summary'] == '' and lead['priority'] == 'unknown'
            assert lead['source_confirmation'] == 'confirmed'
            assert lead['analyses'][0]['mode'] == 'rules'
            assert lead['analyses'][0]['priority'] == 'high'
            lead = call('Save a human-reviewed assessment and owner', 'PATCH', lead_path, {
                'revision': lead['revision'], 'summary': '客户自述三百个 SKU，咨询试用和价格；适配范围待核对。',
                'priority': 'high', 'validity': 'valid', 'valid_reason': '原文明确提出报表试用需求，人工已复核。',
                'owner': '合成验收负责人', 'next_followup_at': (now + timedelta(days=1)).isoformat(),
            })
            old_revision = lead['revision']
            lead = call('Record a manual follow-up', 'POST', lead_path + '/followups', {
                'revision': lead['revision'], 'note': '合成验收：已核对样例字段，等待对方确认试用范围。',
                'occurred_at': now.isoformat(), 'next_followup_at': (now + timedelta(days=2)).isoformat(),
            }, expected=201)
            assert len(lead['followups']) == 1
            call('Reject a stale edit instead of overwriting the follow-up', 'PATCH', lead_path, {
                'revision': old_revision, 'owner': '过期页面负责人',
            }, expected=409)

            product = call('Create a synthetic personal-shop product', 'POST', '/api/personal-shop/products', {
                'name': '合成验收服务', 'sku': 'ACQ-ACCEPTANCE-ONLY',
            }, expected=201)
            order = call('Register a synthetic paid order', 'POST', f"/api/personal-shop/products/{product['id']}/orders", {
                'order_no': 'ACQ-SYNTHETIC-ORDER-001', 'quantity': 1, 'paid_amount': '1.00',
                'status': 'completed', 'ordered_on': now.date().isoformat(), 'note': '合成订单，非真实成交。',
            }, expected=201)
            lead = call('Confirm a result with an existing order', 'PATCH', lead_path, {
                'revision': lead['revision'], 'outcome': 'won', 'outcome_note': '合成验收：人工核对订单号后登记。',
                'order_id': order['id'], 'next_followup_at': None,
            })
            overview = call('Review confirmed attribution counts', 'GET', '/api/acquisition/overview')
            assert overview['metrics']['leads_total'] == 1
            assert overview['metrics']['won_total'] == 1
            assert overview['metrics']['confirmed_source_won'] == 1
            assert overview['contents'][0]['won_count'] == 1

            unknown = call('Register an inquiry with an unknown source', 'POST', '/api/acquisition/inquiries', {
                'request_id': 'synthetic-acceptance-inquiry-002', 'customer_name': '合成客户乙',
                'source_platform': '人工登记', 'inquiry_time': now.isoformat(),
                'product_title': '演示库存工作台', 'raw_content': '想试用，但不记得来自哪篇内容。',
            }, expected=201)
            call('Prevent duplicate attribution of the same order', 'PATCH', '/api/acquisition/leads/' + unknown['id'], {
                'revision': unknown['revision'], 'validity': 'valid', 'valid_reason': '合成验收，人工确认需求。',
                'outcome': 'won', 'outcome_note': '尝试重复关联相同合成订单。', 'order_id': order['id'],
            }, expected=409)
            unknown = call('Record a separate manually confirmed result', 'PATCH', '/api/acquisition/leads/' + unknown['id'], {
                'revision': unknown['revision'], 'validity': 'valid', 'valid_reason': '合成验收，人工确认需求。',
                'outcome': 'won', 'outcome_note': '合成验收：手动登记，来源仍未知。',
                'deal_reference': 'ACQ-SYNTHETIC-MANUAL-002',
            })
            overview = call('Keep unknown-source results separate', 'GET', '/api/acquisition/overview')
            assert overview['metrics']['won_total'] == 2
            assert overview['metrics']['confirmed_source_won'] == 1
            assert overview['metrics']['unknown_source_won'] == 1
            assert overview['contents'][0]['won_count'] == 1
            call('Record a later full refund in the original order module', 'PUT', '/api/personal-shop/orders/' + order['id'], {
                'refund_amount': '1.00',
            })
            overview = call('Flag refunded order evidence for human review', 'GET', '/api/acquisition/overview')
            assert overview['metrics']['won_total'] == 1
            assert overview['metrics']['order_review_total'] == 1
            assert overview['metrics']['confirmed_source_won'] == 0
            assert overview['contents'][0]['won_count'] == 0
            init_db()
            persisted = call('Keep follow-ups and attribution across schema initialization', 'GET', lead_path)
            assert len(persisted['followups']) == 1 and persisted['source_content_id'] == content['id']
            assert persisted['order_requires_review'] is True

            queue_payload = {
                'request_id': 'synthetic-acceptance-queue-003', 'customer_name': '合成今日跟进客户',
                'source_platform': '验收渠道', 'inquiry_time': (now - timedelta(hours=1)).isoformat(),
                'product_title': '合成服务', 'raw_content': '请安排今天核查报表字段。',
            }
            planned = call('Create an inquiry for the daily work queue', 'POST',
                           '/api/acquisition/inquiries', queue_payload, expected=201)
            planned = call('Plan a follow-up for today', 'PATCH', '/api/acquisition/leads/' + planned['id'], {
                'revision': planned['revision'], 'owner': '合成队列负责人',
                'next_followup_at': now.replace(hour=23, minute=50, second=0).isoformat(),
            })
            today = call('Find today plans in the work queue', 'GET',
                         '/api/acquisition/leads?stage=today&source_platform=验收渠道')
            assert [row['id'] for row in today['items']] == [planned['id']]
            unassigned = call('Create an inquiry awaiting an owner and plan', 'POST', '/api/acquisition/inquiries', {
                **queue_payload, 'request_id': 'synthetic-acceptance-queue-004',
                'customer_name': '=合成待分配客户', 'raw_content': '+合成原文：希望了解报表试用。',
            }, expected=201)
            waiting = call('Include default state in the unassigned queue', 'GET',
                           '/api/acquisition/leads?stage=unassigned&source_platform=验收渠道')
            assert [row['id'] for row in waiting['items']] == [unassigned['id']]
            waiting = call('Include default state in the unscheduled queue', 'GET',
                           '/api/acquisition/leads?stage=unscheduled&source_platform=验收渠道')
            assert [row['id'] for row in waiting['items']] == [unassigned['id']]
            owner_page = call('Filter by the exact assigned owner', 'GET',
                              '/api/acquisition/leads?owner=合成队列负责人&source_platform=验收渠道')
            assert owner_page['total'] == 1
            scoped = call('Scope metrics by inquiry date and source platform', 'GET',
                          '/api/acquisition/overview?source_platform=验收渠道&date_from=' +
                          queue_payload['inquiry_time'][:10] + '&date_to=' + now.date().isoformat())
            assert scoped['metrics']['leads_total'] == 2
            assert scoped['metrics']['today_count'] >= 1
            assert scoped['metrics']['unassigned_count'] == scoped['metrics']['unscheduled_count'] == 1
            assert scoped['scope']['basis'] == 'inquiry_time' and scoped['scope']['timezone'] == 'Asia/Shanghai'
            assert len(scoped['contents']) == 1 and scoped['contents'][0]['leads_count'] == 0
            response = client.get('/api/acquisition/export.csv', params={
                'source_platform': '验收渠道', 'stage': 'unassigned',
            })
            assert response.status_code == 200, response.text[:500]
            assert response.content.startswith(b'\xef\xbb\xbf')
            exported = list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))
            assert len(exported) == 2
            assert "'=合成待分配客户" in exported[1] and "'+合成原文：希望了解报表试用。" in exported[1]
            checks.append({'action': 'Download only filtered rows with spreadsheet-safe text',
                           'http_status': response.status_code, 'result': 'passed'})
            call('Reject a reversed inquiry date range', 'GET',
                 '/api/acquisition/overview?date_from=2026-11-02&date_to=2026-11-01', expected=422)

        report = {
            'date': now.date().isoformat(), 'scope': 'Synthetic in-process acquisition workflow acceptance',
            'checks': checks, 'all_passed': True, 'metrics': overview['metrics'],
            'operations_metrics': scoped['metrics'],
            'limits': ['No real customers or published content', 'No model or external platform calls',
                       'No workers started', 'No production database or .env loaded',
                       'Manual deal references record human assertions, not verified platform transactions'],
        }
        output = args.output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'all_passed': True, 'checks': len(checks), 'report': str(output)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
