"""Exercise the local preview through HTTP and the real MCP client, using a new synthetic source."""
import argparse
import io
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'backend'))
from app.mcp_client import discover_tools, call_tool  # noqa: E402

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--base-url', default='http://127.0.0.1:3100')
parser.add_argument('--output', type=Path, default=root / 'docs/validation/2026-10-14-commerce-operations-live.json')
args = parser.parse_args()
endpoint = urlsplit(args.base_url)
if endpoint.scheme != 'http' or endpoint.hostname != '127.0.0.1' or endpoint.username or endpoint.password or endpoint.path or endpoint.query or endpoint.fragment:
    parser.error('Use the isolated loopback HTTP preview; this verifier creates synthetic data.')
base = args.base_url.rstrip('/')
api = '/api/commerce/operations'
client = httpx.Client(base_url=base, timeout=30, trust_env=False)


def request(method, path, **kwargs):
    response = client.request(method, api + path, **kwargs)
    response.raise_for_status()
    return response.json()


page = client.get('/admin?view=commerce')
page.raise_for_status()
asset_status = {}
for path in sorted(set(re.findall(r'(/_next/static/[^"\s<>]+\.(?:js|css))', page.text))):
    asset = client.get(path)
    asset.raise_for_status()
    asset_status[path] = asset.status_code
assert asset_status
origin = request('POST', '/demo')
sid = origin['id']
before = request('GET', '/report', params={'source_id': sid, 'lookback': 7})
cup = next(i for i in before['items'] if i['sku'] == 'CUP-A')
assert origin['data_mode'] == 'sample' and cup['suggested_qty'] == 17
assert before['summary']['net_units'] == 28 and before['summary']['risk_skus'] == 1

stream = io.StringIO(newline='')
writer = csv.writer(stream)
writer.writerow(['order_id', 'line_id', 'external_sku', 'order_date', 'quantity', 'status', 'refunded_qty', 'paid_amount', 'ignored_private_column'])
writer.writerow(['DEMO-0', '1', 'XHS-DEMO-A', before['window_start'], 3, 'cancelled', 0, '0.00', 'SYNTHETIC-PRIVATE-VALUE'])
raw = stream.getvalue().encode('utf-8-sig')
uploaded = {'file': ('synthetic-order-correction.csv', raw, 'text/csv')}
inspection = request('POST', '/imports/inspect', data={'kind': 'orders'}, files=uploaded)
preview = request('POST', '/imports/preview', files=uploaded, data={'kind': 'orders', 'source_id': sid,
    'mapping': json.dumps(inspection['suggested_mapping']), 'metadata': json.dumps({'period_start': before['window_start'],
    'period_end': before['window_end'], 'complete_period': False})})
assert preview['valid'] and preview['ignored_columns'] == ['ignored_private_column']
assert 'SYNTHETIC-PRIVATE-VALUE' not in json.dumps(preview)
assert request('GET', '/report', params={'source_id': sid})['summary']['net_units'] == 28
batch = preview['batch_id']
request('POST', f'/imports/{batch}/commit')
assert request('POST', f'/imports/{batch}/commit')['already_committed']
assert request('GET', '/report', params={'source_id': sid})['summary']['net_units'] == 25
request('POST', f'/imports/{batch}/revert')
assert request('GET', '/report', params={'source_id': sid})['summary']['net_units'] == 28
assert request('POST', '/evaluate', json={'source_id': sid})['created'] == 0
todo = before['todos'][0]
request('PATCH', f"/todos/{todo['id']}", json={'status': 'open', 'assignee': '运营（演练）',
    'note': '合成演示：先核对可用库存与供应商交期。', 'due_date': before['as_of']})
history = request('GET', f"/todos/{todo['id']}/events")
assert history[0]['action'] == 'updated'
mcp_url = base + api + '/mcp'
discovery = discover_tools(mcp_url)
assert {t['name'] for t in discovery['tools']} == {'commerce_sources_list', 'commerce_operations_read'}
result = call_tool(mcp_url, 'commerce_operations_read', {'source_id': sid, 'view': 'inventory', 'sku': 'CUP-A'},
    protocol_version=discovery['protocol_version'], protocol_mode=discovery['protocol_mode'])
assert not result['isError'] and result['structuredContent']['rows'][0]['suggested_qty'] == 17
denied = call_tool(mcp_url, 'commerce_operations_read', {'source_id': sid, 'limit': 999},
    protocol_version=discovery['protocol_version'], protocol_mode=discovery['protocol_mode'])
assert denied['isError']
final = request('GET', '/report', params={'source_id': sid})
record = {'checked_at': datetime.now(timezone.utc).isoformat(), 'entry': base + '/admin?view=commerce',
    'scope': 'Isolated local preview, explicit synthetic data, no merchant authorization or model network calls',
    'source': origin, 'admin_status': page.status_code, 'static_assets': asset_status,
    'import_checks': ['inspect and preview', 'unmapped private value excluded', 'preview not live', 'idempotent commit', 'order correction without double count', 'revert restores prior data'],
    'todo_checks': ['evaluation deduplicates', 'owner and note saved', 'audit event present'],
    'mcp': {'protocol_mode': discovery['protocol_mode'], 'protocol_version': discovery['protocol_version'],
            'tools': [t['name'] for t in discovery['tools']], 'read_success': True, 'invalid_arguments_rejected': denied['isError']},
    'report': final, 'real_model_verified': False, 'browser_visual_verified': False}
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'success': True, 'source_id': sid, 'net_units': final['summary']['net_units'], 'suggested_qty': 17,
    'mcp_protocol': discovery['protocol_mode'], 'evidence': str(args.output)}, ensure_ascii=False))
client.close()
