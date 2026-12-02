"""Acceptance tests for the personal-shop workspace, using synthetic local data only."""
from __future__ import annotations

import base64
import json
import urllib.request
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app


ROOT = '/api/personal-shop'


@pytest.fixture
def client(monkeypatch):
    """Never start workers or permit paid model/platform requests in these tests."""
    def no_network(*args, **kwargs):
        raise AssertionError('Personal-shop tests must not use external services')

    monkeypatch.setattr(urllib.request, 'urlopen', no_network)
    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', no_network)
    return TestClient(app)


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def product(client, **overrides):
    payload = {'name': '测试白釉花瓶', 'sku': 'TEST-' + uuid.uuid4().hex[:10]}
    payload.update(overrides)
    return checked(client.post(ROOT + '/products', json=payload), 201)


def detail(client, product_id):
    return checked(client.get(f'{ROOT}/products/{product_id}'))


def draft(client, product_id, **overrides):
    payload = {'kind': 'note', 'mode': 'template', 'angle': '真实桌面摆放'}
    payload.update(overrides)
    return checked(client.post(f'{ROOT}/products/{product_id}/drafts', json=payload), 201)


def order(client, product_id, **overrides):
    payload = {'order_no': 'ORDER-' + uuid.uuid4().hex[:10], 'quantity': 1,
               'paid_amount': '39.90', 'ordered_on': '2026-11-02'}
    payload.update(overrides)
    return checked(client.post(f'{ROOT}/products/{product_id}/orders', json=payload), 201)


def expense(client, product_id, **overrides):
    payload = {'category': 'sample', 'amount': '0.10', 'spent_on': '2026-11-02', 'note': '独立试款支出'}
    payload.update(overrides)
    return checked(client.post(f'{ROOT}/products/{product_id}/expenses', json=payload), 201)


def valid_ai_output(**overrides):
    value = {'title_index': 1, 'intro_index': 1,
             'section_order': ['specs', 'facts', 'price', 'fulfillment', 'policy'],
             'questions': ['摆放比例合适吗？', '实物颜色怎么呈现？', '哪些细节需要确认？'],
             'shot_plan': ['拍桌面完整远景。', '拍自然光下釉面。', '用尺子记录尺寸。']}
    value.update(overrides)
    return json.dumps(value, ensure_ascii=False)


def fake_ai(monkeypatch, output=None):
    from app.routers import personal_shop as router
    from tools.personal_shop import service as svc

    monkeypatch.setattr(router, 'get_model_profile_config', lambda *a: {'apiKey': 'synthetic-private-key', 'model': 'synthetic-editor'})
    response = output if output is not None else valid_ai_output()
    calls = []

    def generate(*args, **kwargs):
        calls.append((args, kwargs))
        return response

    monkeypatch.setattr(svc, 'generate_text', generate)
    return calls


def test_empty_workspace_does_not_seed_fake_products_orders_or_revenue(client):
    data = checked(client.get(ROOT + '/overview'))
    assert data['products'] == []
    assert data['summary']['products_count'] == 0
    assert data['summary']['pending_orders'] == 0
    assert data['summary']['net_receipts'] == '0.00'
    assert data['summary']['trial_expenses'] == '0.00'


def test_unknown_product_returns_controlled_not_found(client):
    assert client.get(ROOT + '/products/no-such-product').status_code == 404
    assert client.post(ROOT + '/products/no-such-product/drafts', json={'kind': 'note', 'mode': 'template'}).status_code == 404


def test_admin_token_is_required_when_configured(client, monkeypatch):
    monkeypatch.setenv('ADMIN_TOKEN', 'synthetic-personal-shop-admin')
    assert client.get(ROOT + '/overview').status_code == 401
    assert client.post(ROOT + '/products', json={'name': '未授权商品'}).status_code == 401
    assert client.get(ROOT + '/overview', headers={'x-admin-token': 'synthetic-personal-shop-admin'}).status_code == 200


def test_regular_user_cannot_access_private_shop_workspace(client, monkeypatch):
    monkeypatch.setattr('app.main.get_session_user', lambda *a: {'id': 'reader', 'username': 'reader', 'role': 'user'})
    assert client.get(ROOT + '/overview').status_code == 403
    assert client.post(ROOT + '/products', json={'name': '越权商品'}).status_code == 403


def test_product_persists_across_fresh_connections_and_repeated_schema_init(client, temp_db):
    from tools.personal_shop.schema import ensure_schema

    created = product(client, name='持久化青釉瓶', sku='CERAMIC-001', purchase_price='12.30')
    saved = checked(client.put(f"{ROOT}/products/{created['id']}", json={'dimensions': '高18cm，口径4cm'}))
    with temp_db.get_conn() as conn:
        ensure_schema(conn)
        ensure_schema(conn)
    temp_db.init_db()
    fresh_client = TestClient(app)
    reloaded = detail(fresh_client, created['id'])['product']
    assert reloaded == saved
    assert reloaded['purchase_price'] == '12.30'
    assert len(checked(fresh_client.get(ROOT + '/overview'))['products']) == 1


def test_unknown_costs_are_not_assumed_zero_or_presented_as_profit(client):
    created = product(client, sale_price='39.90')
    data = detail(client, created['id'])
    assert data['product']['purchase_price'] is None
    assert data['review']['estimated_unit_contribution'] is None
    assert 'profit' not in data['review']
    assert any('不是会计利润' in text for text in data['review']['evidence_notes'])


def test_unit_estimate_uses_exact_decimal_and_accepts_explicit_zero(client, temp_db):
    created = product(client, sale_price='0.30', purchase_price='0.10', packaging_cost='0.20', shipping_cost='0')
    assert detail(client, created['id'])['review']['estimated_unit_contribution'] == '0.00'
    with temp_db.get_conn() as conn:
        values = conn.execute('SELECT sale_price,purchase_price,packaging_cost,shipping_cost FROM personal_shop_products WHERE id=?', (created['id'],)).fetchone()
    assert tuple(values) == (30, 10, 20, 0)


@pytest.mark.parametrize('value', ['-0.01', '1.001', 'NaN', 'Infinity', '1e2', '999999999', True, 12.30])
def test_invalid_money_cannot_be_saved(client, value):
    response = client.post(ROOT + '/products', json={'name': '金额测试杯', 'sku': 'INVALID-MONEY', 'sale_price': value})
    assert response.status_code in {400, 422}
    assert checked(client.get(ROOT + '/overview'))['products'] == []


def test_duplicate_sku_and_unknown_fields_do_not_overwrite_existing_product(client):
    created = product(client, sku='Stable-SKU', name='原商品')
    assert client.post(ROOT + '/products', json={'name': '覆盖尝试', 'sku': 'stable-sku'}).status_code == 409
    assert client.put(f"{ROOT}/products/{created['id']}", json={'id': 'another-product'}).status_code == 422
    assert detail(client, created['id'])['product']['name'] == '原商品'


def test_source_url_preserves_variant_but_removes_tracking_without_fetching(client):
    created = product(client, source_url='https://detail.example.com/item?id=123&skuId=456&utm_source=share&spm=foo#fragment')
    assert created['source_url'] == 'https://detail.example.com/item?id=123&skuId=456'


@pytest.mark.parametrize('url', ['http://example.com/item', 'https://user:password@example.com/item', 'https://127.0.0.1/item', 'javascript:alert(1)'])
def test_unsafe_source_links_are_rejected(client, url):
    assert client.post(ROOT + '/products', json={'name': '链接测试', 'sku': 'URL-TEST', 'source_url': url}).status_code in {400, 422}


def test_free_templates_use_only_product_facts_and_remain_unpublished(client, monkeypatch):
    from tools.personal_shop import service as svc

    monkeypatch.setattr(svc, 'generate_text', lambda *a, **k: pytest.fail('A free template must not call a model'))
    created = product(client, name='唯一测试蓝釉瓶', material='陶瓷', dimensions='高19cm', after_sales='破损请先联系人工核实')
    for kind in ('listing', 'note', 'faq'):
        generated = draft(client, created['id'], kind=kind)
        assert generated['mode'] == 'template'
        assert generated['status'] == 'draft' and generated['published_url'] == ''
        assert generated['model_name'] == '' and generated['stale'] is False
        assert '唯一测试蓝釉瓶' in generated['body']
        assert '高19cm' in generated['body']
        assert '待核实' in generated['body']
        assert '未自动发布' in generated['body']
    assert detail(client, created['id'])['orders'] == []


def test_missing_order_cost_blocks_total_cash_flow_until_actual_cost_is_entered(client):
    created = product(client, purchase_price='1.00', sale_price='39.90', packaging_cost='1', shipping_cost='1')
    item = order(client, created['id'])
    first = detail(client, created['id'])['review']
    assert item['source'] == 'manual'
    assert first['missing_cost_orders'] == 1
    assert first['recorded_net_cash_flow'] is None
    assert first['known_order_contribution'] == '0.00'
    checked(client.put(f"{ROOT}/orders/{item['id']}", json={'cost_amount': '20.10'}))
    actual = detail(client, created['id'])['review']
    assert actual['missing_cost_orders'] == 0
    assert actual['known_order_contribution'] == '19.80'
    assert actual['recorded_net_cash_flow'] == '19.80'
    checked(client.put(f"{ROOT}/orders/{item['id']}", json={'cost_amount': None}))
    assert detail(client, created['id'])['review']['recorded_net_cash_flow'] is None


def test_refunds_and_trial_expenses_are_counted_once_using_cents(client):
    created = product(client)
    item = order(client, created['id'], paid_amount='0.30', refund_amount='0.10', cost_amount='0.10', quantity=2)
    expense(client, created['id'], amount='0.10')
    review = detail(client, created['id'])['review']
    assert item['paid_amount'] == '0.30'
    assert review['net_receipts'] == '0.20'
    assert review['refund_total'] == '0.10'
    assert review['known_order_contribution'] == '0.10'
    assert review['trial_expenses'] == '0.10'
    assert review['recorded_net_cash_flow'] == '0.00'


def test_refund_cannot_exceed_paid_amount_on_create_or_partial_update(client):
    created = product(client)
    payload = {'order_no': 'INVALID-REFUND', 'quantity': 1, 'paid_amount': '2.00', 'refund_amount': '2.01', 'ordered_on': '2026-11-02'}
    assert client.post(f"{ROOT}/products/{created['id']}/orders", json=payload).status_code in {400, 422}
    item = order(client, created['id'], paid_amount='2.00', refund_amount='1.00')
    assert client.put(f"{ROOT}/orders/{item['id']}", json={'refund_amount': '2.01'}).status_code == 400
    assert client.put(f"{ROOT}/orders/{item['id']}", json={'paid_amount': '0.99'}).status_code == 400
    assert detail(client, created['id'])['orders'][0]['refund_amount'] == '1.00'
    assert detail(client, created['id'])['orders'][0]['paid_amount'] == '2.00'


def test_duplicate_orders_are_blocked_globally_without_double_counting(client):
    first, second = product(client), product(client)
    order(client, first['id'], order_no='Stable-Order')
    duplicate = {'order_no': 'stable-order', 'quantity': 1, 'paid_amount': '39.90', 'ordered_on': '2026-11-02'}
    assert client.post(f"{ROOT}/products/{second['id']}/orders", json=duplicate).status_code == 409
    assert len(detail(client, first['id'])['orders']) == 1
    assert detail(client, second['id'])['orders'] == []
    assert checked(client.get(ROOT + '/overview'))['summary']['net_receipts'] == '39.90'


def test_invalid_dates_quantities_and_spoofed_sources_are_rejected(client):
    created = product(client)
    base = {'order_no': 'INVALID-ORDER', 'quantity': 1, 'paid_amount': '1.00', 'ordered_on': '2026-11-02'}
    for changes in ({'quantity': 0}, {'quantity': True}, {'ordered_on': '2026-02-30'}, {'source': 'platform_verified'}):
        assert client.post(f"{ROOT}/products/{created['id']}/orders", json={**base, **changes}).status_code == 422
    assert detail(client, created['id'])['orders'] == []


def test_manual_observations_do_not_invent_orders_or_automatic_attribution(client):
    created = product(client)
    observed = checked(client.post(f"{ROOT}/products/{created['id']}/observations", json={
        'observed_on': '2026-11-02', 'impressions': 200, 'product_visits': 12, 'note': '人工抄录平台数据'}), 201)
    data = detail(client, created['id'])
    assert observed['source'] == 'manual'
    assert data['review']['orders_count'] == 0
    assert data['review']['net_receipts'] == '0.00'
    assert data['review']['latest_observation']['product_visits'] == 12
    assert any('未做笔记到订单的自动归因' in item for item in data['review']['evidence_notes'])


def test_fulfillment_and_after_sale_tasks_follow_recorded_order_state(client):
    created = product(client)
    item = order(client, created['id'], issue='damage')
    assert {task['kind'] for task in detail(client, created['id'])['review']['todos']} == {'fulfillment', 'damage'}
    checked(client.put(f"{ROOT}/orders/{item['id']}", json={'status': 'shipped', 'issue': 'none'}))
    assert [task['kind'] for task in detail(client, created['id'])['review']['todos']] == ['tracking']
    checked(client.put(f"{ROOT}/orders/{item['id']}", json={'tracking_no': 'TEST-TRACKING'}))
    assert detail(client, created['id'])['review']['todos'] == []


def test_missing_model_returns_clear_conflict_without_creating_fake_ai_draft(client, monkeypatch):
    from app.routers import personal_shop as router
    from tools.personal_shop import service as svc

    monkeypatch.setattr(router, 'get_model_profile_config', lambda *a: {})
    monkeypatch.setattr(svc, 'generate_text', lambda *a, **k: pytest.fail('Missing configuration must prevent model calls'))
    created = product(client)
    assert client.post(f"{ROOT}/products/{created['id']}/drafts", json={'kind': 'note', 'mode': 'ai'}).status_code == 409
    assert detail(client, created['id'])['drafts'] == []


def test_ai_selects_structure_but_cannot_replace_product_facts_or_publish(client, monkeypatch):
    calls = fake_ai(monkeypatch)
    created = product(client, name='指定实物花瓶', dimensions='实测高17.5cm', facts='釉面有自然色差')
    generated = draft(client, created['id'], mode='ai')
    assert len(calls) == 1
    assert generated['model_name'] == 'synthetic-editor'
    assert generated['status'] == 'draft' and generated['published_url'] == ''
    assert '实测高17.5cm' in generated['body'] and '釉面有自然色差' in generated['body']
    assert 'AI 拍摄提纲：待执行，非实测结论' in generated['body']
    assert '摆放比例合适吗？' in generated['body']
    assert 'synthetic-private-key' not in json.dumps(generated)


def test_provider_failure_is_sanitized_and_keeps_existing_drafts(client, monkeypatch):
    from tools.personal_shop import service as svc

    fake_ai(monkeypatch)
    created = product(client)
    existing = draft(client, created['id'])

    def fail(*a, **k):
        raise RuntimeError('synthetic-private-key provider-private-response')

    monkeypatch.setattr(svc, 'generate_text', fail)
    response = client.post(f"{ROOT}/products/{created['id']}/drafts", json={'kind': 'note', 'mode': 'ai'})
    assert response.status_code == 502
    assert 'synthetic-private-key' not in response.text and 'provider-private-response' not in response.text
    assert [item['id'] for item in detail(client, created['id'])['drafts']] == [existing['id']]


@pytest.mark.parametrize('response', ['not JSON', '[]', '{"title_index":true,"intro_index":0,"section_order":[]}',
    '{"title_index":0,"intro_index":0,"section_order":["invented"],"body":"伪造销量一万件"}'])
def test_invalid_ai_output_cannot_be_saved_as_finished_content(client, monkeypatch, response):
    fake_ai(monkeypatch, response)
    created = product(client)
    result = client.post(f"{ROOT}/products/{created['id']}/drafts", json={'kind': 'note', 'mode': 'ai'})
    assert result.status_code == 502
    assert '伪造销量' not in result.text
    assert detail(client, created['id'])['drafts'] == []


def test_fact_change_during_ai_generation_cannot_save_outdated_content(client, monkeypatch):
    from tools.personal_shop import service as svc

    fake_ai(monkeypatch)
    created = product(client, dimensions='高17cm')

    def change_product(*a, **k):
        checked(client.put(f"{ROOT}/products/{created['id']}", json={'dimensions': '高19cm'}))
        return valid_ai_output()

    monkeypatch.setattr(svc, 'generate_text', change_product)
    assert client.post(f"{ROOT}/products/{created['id']}/drafts", json={'kind': 'note', 'mode': 'ai'}).status_code == 409
    assert detail(client, created['id'])['drafts'] == []


def test_material_fact_change_invalidates_old_approval_but_not_other_product(client):
    first, second = product(client, dimensions='高17cm'), product(client)
    old = draft(client, first['id'])
    other = draft(client, second['id'])
    checked(client.put(f"{ROOT}/drafts/{old['id']}", json={'status': 'approved'}))
    saved = checked(client.put(f"{ROOT}/products/{first['id']}", json={'dimensions': '高19cm'}))
    assert saved['revision'] == first['revision'] + 1
    state = detail(client, first['id'])['drafts'][0]
    assert state['stale'] is True
    assert client.put(f"{ROOT}/drafts/{old['id']}", json={'status': 'approved'}).status_code == 409
    assert client.put(f"{ROOT}/drafts/{old['id']}", json={'status': 'published', 'published_url': 'https://www.xiaohongshu.com/explore/123'}).status_code == 409
    assert detail(client, second['id'])['drafts'][0]['id'] == other['id']
    assert detail(client, second['id'])['drafts'][0]['stale'] is False
    assert draft(client, first['id'])['stale'] is False


def test_editing_content_requires_reapproval_before_manual_publication(client):
    created = product(client)
    generated = draft(client, created['id'])
    url = 'https://www.xiaohongshu.com/explore/123'
    assert client.put(f"{ROOT}/drafts/{generated['id']}", json={'status': 'published', 'published_url': url}).status_code == 409
    approved = checked(client.put(f"{ROOT}/drafts/{generated['id']}", json={'status': 'approved'}))
    assert approved['published_url'] == ''
    assert client.put(f"{ROOT}/drafts/{generated['id']}", json={'status': 'published'}).status_code == 400
    edited = checked(client.put(f"{ROOT}/drafts/{generated['id']}", json={'body': '人工核对后的新正文', 'status': 'approved'}))
    assert edited['status'] == 'draft'
    checked(client.put(f"{ROOT}/drafts/{generated['id']}", json={'status': 'approved'}))
    registered = checked(client.put(f"{ROOT}/drafts/{generated['id']}", json={'status': 'published', 'published_url': url}))
    assert registered['status'] == 'published' and registered['published_url'] == url
    assert '人工登记已发布' in client.get(f"{ROOT}/products/{created['id']}/export").text


def test_export_is_scoped_to_one_product_and_marks_stale_content(client):
    first = product(client, name='EXPORT-ONLY-FIRST', sku='EXPORT-FIRST')
    second = product(client, name='PRIVATE-SECOND-PRODUCT', sku='EXPORT-SECOND')
    draft(client, first['id'])
    draft(client, second['id'])
    expense(client, second['id'], note='SECOND-PRIVATE-EXPENSE')
    order(client, second['id'], order_no='SECOND-PRIVATE-ORDER')
    checked(client.put(f"{ROOT}/products/{first['id']}", json={'dimensions': '高19cm'}))
    exported = client.get(f"{ROOT}/products/{first['id']}/export")
    assert exported.status_code == 200
    assert exported.headers['content-type'].startswith('text/markdown')
    assert 'EXPORT-ONLY-FIRST' in exported.text
    assert '已失效，需重新生成' in exported.text
    assert '未自动发布' in exported.text
    for private in ('PRIVATE-SECOND-PRODUCT', 'EXPORT-SECOND', 'SECOND-PRIVATE-ORDER', 'SECOND-PRIVATE-EXPENSE'):
        assert private not in exported.text


PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jJ1kAAAAASUVORK5CYII=')


def upload(client, product_id, raw=PNG, filename='original.png', kind='photo'):
    return client.post(f'{ROOT}/products/{product_id}/assets', data={'kind': kind, 'label': '原始实拍'},
                       files={'file': (filename, raw, 'application/octet-stream')})


def test_original_media_download_preserves_bytes_and_hides_local_paths(client):
    created = product(client)
    asset = checked(upload(client, created['id'], filename='../original.png'), 201)
    assert asset['filename'] == 'original.png'
    assert 'path' not in asset
    assert asset['size_bytes'] == len(PNG)
    response = client.get(asset['url'])
    assert response.status_code == 200 and response.content == PNG
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['cache-control'] == 'private, no-store'


def test_media_lists_are_product_scoped_and_missing_product_is_rejected(client):
    first, second = product(client), product(client)
    asset = checked(upload(client, first['id']), 201)
    assert [item['id'] for item in checked(client.get(f"{ROOT}/products/{first['id']}/assets"))] == [asset['id']]
    assert checked(client.get(f"{ROOT}/products/{second['id']}/assets")) == []
    assert upload(client, 'missing-product').status_code == 404


@pytest.mark.parametrize('name,raw', [('script.html', b'<script>alert(1)</script>'), ('image.png', b'<html>not image</html>'), ('empty.png', b'')])
def test_unsupported_disguised_or_empty_media_is_not_saved(client, name, raw):
    created = product(client)
    assert upload(client, created['id'], raw=raw, filename=name).status_code == 400
    assert checked(client.get(f"{ROOT}/products/{created['id']}/assets")) == []


def test_oversized_media_leaves_no_asset_row_or_partial_file(client, monkeypatch, temp_db):
    from tools.personal_shop import media

    monkeypatch.setattr(media, 'MAX_BYTES', len(PNG) - 1)
    created = product(client)
    assert upload(client, created['id']).status_code == 400
    assert checked(client.get(f"{ROOT}/products/{created['id']}/assets")) == []
    folder = temp_db.UPLOAD_DIR / 'personal-shop'
    assert not folder.exists() or list(folder.iterdir()) == []


def test_missing_original_media_returns_not_found(client, temp_db):
    created = product(client)
    asset = checked(upload(client, created['id']), 201)
    with temp_db.get_conn() as conn:
        stored = conn.execute('SELECT path FROM personal_shop_assets WHERE id=?', (asset['id'],)).fetchone()[0]
    from pathlib import Path
    Path(stored).unlink()
    assert client.get(asset['url']).status_code == 404
    assert client.get(ROOT + '/assets/missing/file').status_code == 404


def test_live_video_original_is_preserved_without_simulated_conversion(client):
    created = product(client)
    raw = b'\x00\x00\x00\x18ftypqt  SYNTHETIC-ORIGINAL-MOV-BYTES'
    asset = checked(upload(client, created['id'], raw=raw, filename='IMG_001.MOV', kind='live'), 201)
    assert asset['kind'] == 'live' and asset['content_type'] == 'video/quicktime'
    assert client.get(asset['url']).content == raw


@pytest.mark.parametrize('unsupported', ['亲测很好用。', '容量500毫升。', '保证包邮。', '访问https://example.com。'])
def test_ai_shoot_plan_rejects_unverified_claims_numbers_or_external_links(client, monkeypatch, unsupported):
    fake_ai(monkeypatch, valid_ai_output(shot_plan=[unsupported, '拍自然光下釉面。', '用尺子记录尺寸。']))
    created = product(client)
    assert client.post(f"{ROOT}/products/{created['id']}/drafts", json={'kind': 'note', 'mode': 'ai'}).status_code == 502
    assert detail(client, created['id'])['drafts'] == []


def test_pasted_product_preview_is_explicit_reversible_and_does_not_save(client):
    result = checked(client.post(ROOT + '/import-preview', json={
        'text': '商品名称：素釉花瓶\n材质：陶瓷\n尺寸：高18cm\n拿货价：￥12.30元\n售价：39.9元\n交期：3天\nSKU：CERAMIC-001\n未经标注的供应商备注',
        'source_url': 'https://detail.example.com/item?id=123&utm_source=share'}))
    assert result['fields'] == {'name': '素釉花瓶', 'material': '陶瓷', 'dimensions': '高18cm',
        'purchase_price': '12.30', 'sale_price': '39.90', 'lead_days': 3, 'sku': 'CERAMIC-001',
        'source_url': 'https://detail.example.com/item?id=123'}
    assert result['unparsed'] == ['未经标注的供应商备注']
    assert any('未保存或上架' in text for text in result['warnings'])
    assert checked(client.get(ROOT + '/overview'))['products'] == []


def test_pasted_price_ranges_starting_prices_and_conflicts_require_review(client):
    result = checked(client.post(ROOT + '/import-preview', json={'text':
        '名称：首个款式\n名称：另一个款式\n拿货价：12-18元\n售价：39元起\n交期：现货\n链接：https://127.0.0.1/private'}))
    assert result['fields'] == {'name': '首个款式'}
    assert len(result['unparsed']) == 5
    assert any('重复' in text for text in result['warnings'])
    assert checked(client.get(ROOT + '/overview'))['products'] == []


def test_import_preview_rejects_blank_or_oversized_text_and_unsafe_source(client):
    for payload in ({'text': '  '}, {'text': 'x' * 30001}, {'text': '名称：花瓶', 'source_url': 'http://example.com/item'}):
        assert client.post(ROOT + '/import-preview', json=payload).status_code == 422


def configured_images(monkeypatch):
    from app.routers import personal_shop_assets as router

    monkeypatch.setattr(router, 'get_capability_config', lambda *a: {'apiKey': 'synthetic-image-private-key'})
    calls = []

    def submit(conn, workflow_id, args, kwargs, *, product_task_id):
        row = dict(conn.execute('SELECT * FROM product_tasks WHERE id=?', (product_task_id,)).fetchone())
        calls.append({'workflow': workflow_id, 'args': args, 'kwargs': kwargs, 'product_task_id': product_task_id, 'task': row})
        return {'job_id': 'synthetic-image-job', 'status': 'pending', 'poll_url': '/api/task-queue/synthetic-image-job'}

    monkeypatch.setattr(router, 'submit_job', submit)
    return calls


def scene(client, product_id, asset_id, **overrides):
    payload = {'asset_id': asset_id, 'scene': '自然光下的真实餐桌', 'aspect_ratio': '3:4'}
    payload.update(overrides)
    return client.post(f'{ROOT}/products/{product_id}/images', json=payload)


def test_image_adapter_requires_configuration_without_creating_placeholder_tasks(client, monkeypatch, temp_db):
    from app.routers import personal_shop_assets as router

    monkeypatch.setattr(router, 'get_capability_config', lambda *a: {})
    monkeypatch.setattr(router, 'submit_job', lambda *a, **k: pytest.fail('Unconfigured images must not enqueue'))
    created = product(client)
    asset = checked(upload(client, created['id']), 201)
    assert checked(client.get(f"{ROOT}/products/{created['id']}/images")) == {'ready': False, 'tasks': []}
    assert scene(client, created['id'], asset['id']).status_code == 409
    with temp_db.get_conn() as conn:
        assert conn.execute('SELECT count(*) FROM product_tasks').fetchone()[0] == 0
        assert conn.execute('SELECT count(*) FROM personal_shop_image_tasks').fetchone()[0] == 0


def test_image_adapter_passes_real_subject_to_both_reference_fields(client, monkeypatch):
    calls = configured_images(monkeypatch)
    created = product(client, name='真实陶瓷主体', category='花器')
    asset = checked(upload(client, created['id']), 201)
    result = checked(scene(client, created['id'], asset['id']), 202)
    assert result['status'] == 'pending'
    assert len(calls) == 1 and calls[0]['workflow'] == 'product-main-image'
    task = calls[0]['task']
    expected = 'data:image/png;base64,' + base64.b64encode(PNG).decode('ascii')
    assert task['product_image'] == expected
    assert json.loads(task['reference_image']) == [expected]
    assert task['product_name'] == created['name'] and task['product_category'] == '花器'
    assert task['main_image_ratio'] == '3:4'
    assert '保持器型、釉色' in task['prompt']
    assert '自然光下的真实餐桌' in task['prompt']
    listing = checked(client.get(f"{ROOT}/products/{created['id']}/images"))
    assert listing['ready'] is True
    assert listing['tasks'][0]['source_asset_id'] == asset['id']
    assert listing['tasks'][0]['status'] == 'pending'
    assert listing['tasks'][0]['asset_id'] is None
    assert 'data:image' not in json.dumps(listing) and 'synthetic-image-private-key' not in json.dumps(listing)


def test_image_adapter_rejects_other_product_subject_and_non_photo_material(client, monkeypatch):
    calls = configured_images(monkeypatch)
    first, second = product(client), product(client)
    asset = checked(upload(client, first['id']), 201)
    assert scene(client, second['id'], asset['id']).status_code == 400
    for kind in ('reference', 'live'):
        not_photo = checked(upload(client, second['id'], kind=kind), 201)
        assert scene(client, second['id'], not_photo['id']).status_code == 400
    assert calls == []
    assert checked(client.get(f"{ROOT}/products/{second['id']}/images"))['tasks'] == []


def test_image_adapter_rejects_heic_and_oversized_subject_but_retains_originals(client, monkeypatch, temp_db):
    calls = configured_images(monkeypatch)
    created = product(client)
    heic = checked(upload(client, created['id'], raw=b'\x00\x00\x00\x18ftypheicSYNTHETIC-ORIGINAL', filename='original.heic'), 201)
    assert scene(client, created['id'], heic['id']).status_code == 400
    png = checked(upload(client, created['id']), 201)
    with temp_db.get_conn() as conn:
        conn.execute('UPDATE personal_shop_assets SET size_bytes=? WHERE id=?', (8 * 1024 * 1024 + 1, png['id']))
    assert scene(client, created['id'], png['id']).status_code == 400
    assert len(checked(client.get(f"{ROOT}/products/{created['id']}/assets"))) == 2
    assert calls == []


@pytest.mark.parametrize('filename,raw,mime', [('subject.jpg', b'\xff\xd8\xffSYNTHETIC-JPEG', 'image/jpeg'),
    ('subject.webp', b'RIFF\x00\x00\x00\x00WEBPSYNTHETIC-WEBP', 'image/webp')])
def test_image_adapter_accepts_supported_subject_formats(client, monkeypatch, filename, raw, mime):
    calls = configured_images(monkeypatch)
    created = product(client)
    asset = checked(upload(client, created['id'], raw=raw, filename=filename), 201)
    checked(scene(client, created['id'], asset['id']), 202)
    expected = f'data:{mime};base64,' + base64.b64encode(raw).decode('ascii')
    assert calls[0]['task']['product_image'] == expected
    assert json.loads(calls[0]['task']['reference_image']) == [expected]


def test_image_adapter_blocks_duplicate_active_tasks_and_allows_retry_after_failure(client, monkeypatch, temp_db):
    calls = configured_images(monkeypatch)
    created = product(client)
    asset = checked(upload(client, created['id']), 201)
    checked(scene(client, created['id'], asset['id']), 202)
    assert scene(client, created['id'], asset['id']).status_code == 409
    assert len(calls) == 1
    with temp_db.get_conn() as conn:
        conn.execute("UPDATE product_tasks SET main_image_status='running' WHERE id=?", (calls[0]['product_task_id'],))
    assert scene(client, created['id'], asset['id']).status_code == 409
    with temp_db.get_conn() as conn:
        conn.execute("UPDATE product_tasks SET main_image_status='failed' WHERE id=?", (calls[0]['product_task_id'],))
    checked(scene(client, created['id'], asset['id']), 202)
    assert len(calls) == 2


def test_image_queue_failure_rolls_back_product_task_and_link(client, monkeypatch, temp_db):
    from app.routers import personal_shop_assets as router
    from app.workflow_registry import WorkflowRegistryError

    configured_images(monkeypatch)

    def fail(*a, **k):
        raise WorkflowRegistryError('synthetic workflow failure')

    monkeypatch.setattr(router, 'submit_job', fail)
    created = product(client)
    asset = checked(upload(client, created['id']), 201)
    assert scene(client, created['id'], asset['id']).status_code == 409
    with temp_db.get_conn() as conn:
        assert conn.execute('SELECT count(*) FROM product_tasks').fetchone()[0] == 0
        assert conn.execute('SELECT count(*) FROM personal_shop_image_tasks').fetchone()[0] == 0


def test_image_adapter_endpoints_and_media_are_private_admin_routes(client, monkeypatch):
    configured_images(monkeypatch)
    created = product(client)
    asset = checked(upload(client, created['id']), 201)
    monkeypatch.setenv('ADMIN_TOKEN', 'synthetic-private-admin')
    assert client.get(f"{ROOT}/products/{created['id']}/images").status_code == 401
    assert scene(client, created['id'], asset['id']).status_code == 401
    assert client.get(asset['url']).status_code == 401
    assert client.get(f"{ROOT}/products/{created['id']}/images", headers={'x-admin-token': 'synthetic-private-admin'}).status_code == 200
    monkeypatch.setattr('app.main.get_session_user', lambda *a: {'id': 'reader', 'username': 'reader', 'role': 'user'})
    assert client.get(f"{ROOT}/products/{created['id']}/images").status_code == 403
    assert scene(client, created['id'], asset['id']).status_code == 403
    assert client.get(asset['url']).status_code == 403


def test_image_adapter_unknown_product_or_asset_is_controlled_not_found(client, monkeypatch):
    configured_images(monkeypatch)
    created = product(client)
    assert client.get(ROOT + '/products/missing/images').status_code == 404
    assert scene(client, created['id'], 'missing-asset').status_code == 404
    assert scene(client, 'missing', 'missing-asset').status_code == 404


def test_sku_can_be_generated_from_name_only_and_remains_stable(client, temp_db):
    first = checked(client.post(ROOT + '/products', json={'name': '无需先想编码的花瓶'}), 201)
    second = checked(client.post(ROOT + '/products', json={'name': '第二只花瓶', 'sku': ''}), 201)
    assert first['sku'].startswith('PS-') and second['sku'].startswith('PS-')
    assert first['sku'] != second['sku']
    revised = checked(client.put(f"{ROOT}/products/{first['id']}", json={'sku': '', 'material': '陶瓷'}))
    assert revised['sku'] == first['sku']
    temp_db.init_db()
    assert detail(TestClient(app), first['id'])['product']['sku'] == first['sku']


def test_expense_correction_updates_one_record_and_recalculates_only_its_product(client, temp_db):
    first, second = product(client), product(client)
    original = expense(client, first['id'], amount='10.10', note='录入有误')
    other = expense(client, second['id'], amount='20.20')
    changed = checked(client.put(f"{ROOT}/expenses/{original['id']}", json={
        'amount': '0.30', 'category': 'content', 'note': '纠正后的实拍支出', 'spent_on': '2026-11-01'}))
    assert changed['id'] == original['id'] and changed['product_id'] == first['id']
    assert changed['amount'] == '0.30' and changed['note'] == '纠正后的实拍支出'
    assert changed['created_at'] == original['created_at']
    actual = detail(client, first['id'])
    assert len(actual['expenses']) == 1
    assert actual['review']['trial_expenses'] == '0.30'
    assert actual['review']['recorded_net_cash_flow'] == '-0.30'
    assert detail(client, second['id'])['expenses'] == [other]
    assert checked(client.get(ROOT + '/overview'))['summary']['trial_expenses'] == '20.50'
    temp_db.init_db()
    assert detail(TestClient(app), first['id'])['expenses'] == [changed]


@pytest.mark.parametrize('changes', [{'amount': '-0.01'}, {'amount': '1.001'}, {'amount': True},
    {'amount': None}, {'note': None}, {'spent_on': '2026-02-30'}, {'product_id': 'other-product'}])
def test_expense_correction_rejects_bad_values_and_reassignment_atomically(client, changes):
    created = product(client)
    original = expense(client, created['id'], amount='1.20')
    assert client.put(f"{ROOT}/expenses/{original['id']}", json=changes).status_code in {400, 422}
    assert detail(client, created['id'])['expenses'] == [original]


def test_expense_correction_missing_record_and_private_access(client, monkeypatch):
    assert client.put(ROOT + '/expenses/missing', json={'amount': '1.00'}).status_code == 404
    created = product(client)
    original = expense(client, created['id'])
    monkeypatch.setenv('ADMIN_TOKEN', 'synthetic-admin-only')
    assert client.put(f"{ROOT}/expenses/{original['id']}", json={'amount': '0.20'}).status_code == 401
    monkeypatch.setattr('app.main.get_session_user', lambda *a: {'id': 'reader', 'username': 'reader', 'role': 'user'})
    assert client.put(f"{ROOT}/expenses/{original['id']}", json={'amount': '0.20'}).status_code == 403
