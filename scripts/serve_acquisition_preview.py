"""Loopback acquisition preview with synthetic, independent persistent data.

Never loads .env, starts workers, publishes content, sends messages or calls a model.
The normal Plan application uses its own data and explicitly configured model.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]


def seed_demo(client):
    """Exercise ordinary API validation while seeding synthetic examples once."""
    def request(method, path, payload=None):
        response = client.request(method, '/api/acquisition' + path, json=payload)
        if not response.is_success:
            raise RuntimeError(f'Demo setup failed: {method} {path} (HTTP {response.status_code})')
        return response.json()

    if request('GET', '/overview')['contents']:
        return
    fixture = json.loads((ROOT / 'samples/acquisition-demo.json').read_text(encoding='utf-8'))
    content = request('POST', '/contents', fixture['content'])
    content = request('PATCH', '/contents/' + content['id'], {
        'revision': content['revision'], 'status': 'reviewed',
    })
    content = request('PATCH', '/contents/' + content['id'], {
        'revision': content['revision'], 'status': 'published',
        'published_url': 'https://example.com/demo/inventory-workbench',
    })
    now = datetime.now(ZoneInfo('Asia/Shanghai')).replace(microsecond=0)
    for index, item in enumerate(fixture['inquiries']):
        values = dict(item, inquiry_time=(now - timedelta(hours=index + 1)).isoformat())
        if index == 0:
            values.update(source_content_id=content['id'], source_confirmation='pending',
                          source_note='合成演示关联，待人工确认；非真实平台来源。')
        lead = request('POST', '/inquiries', values)
        if index == 0:
            request('PATCH', '/leads/' + lead['id'], {
                'revision': lead['revision'], 'owner': '演示负责人',
                'next_followup_at': (now + timedelta(days=1)).isoformat(),
            })
        elif index == 2:
            request('PATCH', '/leads/' + lead['id'], {
                'revision': lead['revision'], 'validity': 'invalid',
                'valid_reason': '合成演示：对方明确表示不需要且不希望被联系。',
                'outcome': 'lost', 'outcome_note': '合成演示：按明确拒绝结束跟进。',
            })


def seed_followup_examples(client):
    """Add missing synthetic queue examples; retain all subsequent human edits."""
    now = datetime.now(ZoneInfo('Asia/Shanghai')).replace(microsecond=0)
    examples = (
        ('queue-today-v2', '队列演示：今日核查（合成）', '小红书',
         '想先核查库存报表字段，今天方便确认试用范围吗？',
         now.replace(hour=23, minute=50, second=0)),
        ('queue-overdue-v2', '队列演示：逾期待办（合成）', '人工登记',
         '已主动咨询报表分析，希望负责人确认适配范围。',
         now - timedelta(minutes=30)),
    )
    for request_id, customer_name, platform, raw_content, next_at in examples:
        result = client.get('/api/acquisition/leads', params={'q': customer_name})
        result.raise_for_status()
        if any(row['customer_name'] == customer_name for row in result.json()['items']):
            continue
        response = client.post('/api/acquisition/inquiries', json={
            'request_id': request_id, 'customer_name': customer_name,
            'source_platform': platform, 'inquiry_time': (now - timedelta(hours=2)).isoformat(),
            'product_title': '合成库存工作台', 'raw_content': raw_content,
        })
        response.raise_for_status()
        lead = response.json()
        response = client.patch('/api/acquisition/leads/' + lead['id'], json={
            'revision': lead['revision'], 'owner': '演示负责人',
            'next_followup_at': next_at.isoformat(),
        })
        response.raise_for_status()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=18120)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('--port must be between 1024 and 65535')
    demo_root = ROOT / 'test_outputs' / 'acquisition-local'
    os.environ.update(
        ALLOW_LOCAL_NO_AUTH='true', APP_SESSION_SECRET='', APP_LOGIN_PASSWORD_HASH='', ADMIN_TOKEN='',
        PLAN_DATA_DIR=str(demo_root / 'data'), PLAN_STORAGE_DIR=str(demo_root / 'storage'),
        PLAN_ACQUISITION_DEMO='true',
    )
    sys.path.insert(0, str(ROOT / 'backend'))
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient
    from app.database import init_db
    from app.main import app
    from tools.acquisition import analysis
    import uvicorn

    def no_model_calls(*_args, **_kwargs):
        raise ValueError('合成演示不调用模型；请在正常项目中配置并显式运行模型分析。')

    analysis.generate_text = no_model_calls

    @asynccontextmanager
    async def lifespan(_):
        yield

    app.router.lifespan_context = lifespan

    @app.middleware('http')
    async def preview_mutations(request, call_next):
        if request.method not in {'GET', 'HEAD', 'OPTIONS'} and not request.url.path.startswith('/api/acquisition/'):
            return JSONResponse({'detail': '这是独立获客演示；其他模块的修改请在正常项目中操作。'}, status_code=403)
        return await call_next(request)

    @app.get('/api/acquisition-preview')
    def preview_info():
        return {'preview': 'acquisition-synthetic', 'model_calls': False, 'workers_started': False,
                'revision': '2026-11-13-operations-v2'}

    init_db()
    with TestClient(app) as client:
        seed_demo(client)
        seed_followup_examples(client)
    print(f'Acquisition preview backend: http://127.0.0.1:{args.port}', flush=True)
    print('Independent synthetic data: test_outputs/acquisition-local; no workers or model calls.', flush=True)
    uvicorn.run(app, host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
