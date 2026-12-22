import hashlib
import json
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.manual_jobs import process_next_job
from app.task_queue import LeaseLostError
from app import task_queue
from tools.commerce import public_prices as prices, service, taobao


def create_shop(client):
    response = client.post('/api/commerce/shops', json={'name': '测试店铺', 'platform': 'tmall'})
    assert response.status_code == 201
    return response.json()


def credentials(monkeypatch):
    for key, value in [('TAOBAO_APP_KEY', 'test-key'), ('TAOBAO_APP_SECRET', 'test-secret'), ('TAOBAO_SHOP_SESSION', 'test-session')]:
        monkeypatch.setenv(key, value)


def create_product(client, **kwargs):
    result = client.post('/api/commerce/competitors', json={'label': '测试商品', 'url': 'https://shop.example.com/products/1', **kwargs})
    assert result.status_code == 201, result.text
    return result.json()


def test_unconfigured_shop_does_not_claim_authorization_or_invent_inventory(monkeypatch, temp_db):
    monkeypatch.delenv('TAOBAO_SHOP_SESSION', raising=False)
    client = TestClient(app)
    shop = create_shop(client)
    assert not shop['credentials']['configured']
    assert client.post(f"/api/commerce/shops/{shop['id']}/sync").status_code == 409
    inventory = client.get(f"/api/commerce/shops/{shop['id']}/inventory").json()
    assert inventory['rows'] == [] and inventory['shop']['snapshot_id'] is None
    assert client.post('/api/commerce/shops', json={'name': 'wrong', 'app_secret_env': 'raw-private-secret'}).status_code == 422


def test_top_signature_uses_sorted_utf8_values_without_sign():
    expected = hashlib.md5('secretbar2foo中文secret'.encode()).hexdigest().upper()
    assert taobao.sign_top({'foo': '中文', 'bar': '2', 'sign': 'not-included', 'empty': ''}, 'secret') == expected


def test_top_transport_signing_and_error_redaction(monkeypatch):
    credentials(monkeypatch)
    config = {'app_key_env': 'TAOBAO_APP_KEY', 'app_secret_env': 'TAOBAO_APP_SECRET', 'session_env': 'TAOBAO_SHOP_SESSION'}
    def handle(request):
        assert str(request.url) == taobao.GATEWAY
        body = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        assert body['session'] == 'test-session' and body['sign'] == taobao.sign_top(body, 'test-secret')
        return httpx.Response(200, json={'error_response': {'code': 27, 'msg': 'test-session test-secret'}})
    client = taobao.TaobaoClient(config, transport=httpx.MockTransport(handle))
    with pytest.raises(taobao.CommerceError) as caught:
        client.call('taobao.items.onsale.get', fields='num_iid')
    assert '27' in str(caught.value) and 'test-session' not in str(caught.value) and 'test-secret' not in str(caught.value)
    with pytest.raises(taobao.CommerceError, match='只允许读取'):
        client.call('taobao.item.quantity.update')


class Catalog:
    def call(self, method, **params):
        if method == 'taobao.items.onsale.get':
            assert params['page_no'] == 1
            return {'total_results': 1, 'items': {'item': [{'num_iid': 100, 'title': '商品A', 'num': 7, 'price': '20'}]}}
        if method == 'taobao.items.inventory.get':
            return {'total_results': 1, 'items': {'item': [{'num_iid': 200, 'title': '未上架商品', 'num': 0, 'price': '10'}]}}
        return {'skus': {'sku': [{'num_iid': 100, 'sku_id': 300, 'quantity': 2, 'price': '20.10', 'properties_name': '颜色:白'},
                                 {'num_iid': 100, 'sku_id': 301, 'quantity': 5, 'price': '21'}]}}


def test_inventory_does_not_double_count_item_total_and_sku_rows():
    rows, count = taobao.fetch_inventory(Catalog())
    assert count == 2 and len(rows) == 3
    assert sum(r['quantity'] for r in rows) == 7
    assert [r for r in rows if r['item_id'] == '200'][0]['listing_status'] == 'instock'
    assert [r for r in rows if r['item_id'] == '200'][0]['level'] == 'item'


@pytest.mark.parametrize('bad', ['duplicate', 'missing', 'limit', 'unrequested_sku', 'negative_stock'])
def test_inventory_rejects_incomplete_or_invalid_catalog(bad):
    class InvalidCatalog(Catalog):
        def call(self, method, **params):
            result = super().call(method, **params)
            if method == 'taobao.items.onsale.get':
                if bad == 'duplicate':
                    result['items']['item'] *= 2
                if bad == 'missing':
                    result['items']['item'] = []
                if bad == 'limit':
                    result['total_results'] = 2001
            if method == 'taobao.item.skus.get':
                if bad == 'unrequested_sku':
                    result['skus']['sku'][0]['num_iid'] = 999
                if bad == 'negative_stock':
                    result['skus']['sku'][0]['quantity'] = -1
            return result
    with pytest.raises(taobao.CommerceError):
        taobao.fetch_inventory(InvalidCatalog())


def test_inventory_real_pagination_and_sku_batching():
    class Pages:
        calls = []
        def call(self, method, **p):
            self.calls.append((method, p))
            if method == 'taobao.items.onsale.get':
                start, end = (1, 51) if p['page_no'] == 1 else (51, 52)
                return {'total_results': 51, 'items': {'item': [{'num_iid': i, 'num': 0} for i in range(start, end)]}}
            if method == 'taobao.items.inventory.get':
                return {'total_results': 0}
            return {'skus': {'sku': []}}
    client = Pages()
    rows, count = taobao.fetch_inventory(client)
    assert count == 51 and len(rows) == 51
    sku_calls = [p for m, p in client.calls if m == 'taobao.item.skus.get']
    assert [len(p['num_iids'].split(',')) for p in sku_calls] == [40, 11]


def test_inventory_queue_success_then_failure_preserves_snapshot(monkeypatch, temp_db):
    credentials(monkeypatch)
    client = TestClient(app)
    shop = create_shop(client)
    monkeypatch.setattr(service, 'TaobaoClient', lambda _: Catalog())
    response = client.post(f"/api/commerce/shops/{shop['id']}/sync")
    assert response.status_code == 202
    assert client.post(f"/api/commerce/shops/{shop['id']}/sync").status_code == 409
    assert process_next_job()
    stock = client.get(f"/api/commerce/shops/{shop['id']}/inventory").json()
    snapshot = stock['shop']['snapshot_id']
    assert stock['total'] == 3 and stock['shop']['last_status'] == 'success'
    class Failing:
        def call(self, *args, **kwargs):
            raise taobao.CommerceError('授权失效')
    monkeypatch.setattr(service, 'TaobaoClient', lambda _: Failing())
    assert client.post(f"/api/commerce/shops/{shop['id']}/sync").status_code == 202
    assert process_next_job()
    stock = client.get(f"/api/commerce/shops/{shop['id']}/inventory?low_stock=2").json()
    assert stock['total'] == 2 and stock['shop']['snapshot_id'] == snapshot
    assert stock['shop']['last_status'] == 'failed' and stock['shop']['last_sync_at']
    jobs = client.get('/api/commerce/overview').json()['jobs']
    assert jobs[0]['status'] == 'failed' and jobs[0]['error_message'] == '授权失效'


def test_no_stale_worker_can_publish_inventory(monkeypatch, temp_db):
    shop = create_shop(TestClient(app))
    monkeypatch.setattr(service, 'TaobaoClient', lambda _: Catalog())
    def lost(conn):
        raise LeaseLostError('lost')
    monkeypatch.setattr(service, 'assert_current_lease', lost)
    with temp_db.get_conn() as conn:
        with pytest.raises(LeaseLostError):
            service.sync_inventory(conn, shop['id'])
        assert conn.execute('SELECT count(*) FROM commerce_inventory_snapshots').fetchone()[0] == 0


@pytest.mark.parametrize('url', ['http://127.0.0.1/a', 'http://10.2.3.4/', 'http://169.254.169.254/', 'file:///etc/passwd',
                                    'https://user:secret@example.com/', 'https://localhost/', 'https://example.com:8000/', 'https://foo.local/', 'https://example.com\\@evil.com/'])
def test_price_url_rejects_private_or_credential_destinations(url):
    with pytest.raises(taobao.CommerceError):
        prices.normalized_url(url)


def test_dns_mixed_public_private_answer_is_rejected(monkeypatch):
    monkeypatch.setattr(prices.socket, 'getaddrinfo', lambda *a, **k: [(2, 1, 6, '', ('8.8.8.8', 443)), (2, 1, 6, '', ('127.0.0.1', 443))])
    with pytest.raises(prices.PageError, match='非公开网络'):
        prices.public_addresses('shop.example.com', 443)


def page(url, body='', status=200, headers=None):
    return prices.Page(url, status, headers or {'content-type': 'text/html; charset=utf-8'}, body.encode())


def test_robots_denied_never_fetches_product():
    calls = []
    def fetch(url, **kwargs):
        calls.append(url)
        return page(url, 'User-agent: *\nDisallow: /products')
    result = prices.collect_price('https://shop.example.com/products/1', prices.PublicReader(fetch))
    assert result['status'] == 'robots_denied' and len(calls) == 1 and calls[0].endswith('/robots.txt')


@pytest.mark.parametrize('target', ['http://127.0.0.1/private', 'https://login.taobao.com/member/login.jhtml'])
def test_redirect_is_checked_before_next_request(target):
    calls = []
    def fetch(url, **kwargs):
        calls.append(url)
        if url.endswith('/robots.txt'):
            return page(url, '', 404)
        return page(url, '', 302, {'location': target})
    result = prices.collect_price('https://shop.example.com/product', prices.PublicReader(fetch))
    assert result['status'] in {'invalid_data', 'login_required'} and len(calls) == 2


def product_html(offers):
    return '<title>商品</title><script type="application/ld+json">' + json.dumps({'@type': 'Product', 'name': '规格A', 'offers': offers}) + '</script>'


def test_extracts_only_structured_product_price_and_currency():
    result = prices.extract_price(product_html({'@type': 'Offer', 'price': '129.90', 'priceCurrency': 'CNY'}), 'https://shop.example.com/p')
    assert result['status'] == 'ok' and result['price'] == '129.90' and result['currency'] == 'CNY'
    for html in ['售价999，券后99，运费5', product_html({'price': 10}), '<title>登录淘宝</title>' + product_html({'price': 10, 'priceCurrency': 'CNY'})]:
        with pytest.raises(prices.PageError):
            prices.extract_price(html, 'https://shop.example.com/p')


def test_offer_range_is_not_reported_as_a_single_price():
    result = prices.extract_price(product_html([{'price': '20', 'priceCurrency': 'CNY'}, {'price': '30', 'priceCurrency': 'CNY'}]), 'https://shop.example.com/p')
    assert result['status'] == 'range' and result['price'] is None and (result['low_price'], result['high_price']) == ('20', '30')
    result = prices.extract_price(product_html({'@type': 'AggregateOffer', 'lowPrice': '10', 'highPrice': '99', 'priceCurrency': 'CNY'}), 'https://shop.example.com/p')
    assert result['status'] == 'range' and result['price'] is None


def test_conflicting_products_currency_and_verification_are_not_prices():
    a = product_html({'price': '20', 'priceCurrency': 'CNY'})
    for html in [a + a, '<title>安全验证</title>' + a, product_html([{'price': '20', 'priceCurrency': 'CNY'}, {'price': '20', 'priceCurrency': 'USD'}])]:
        with pytest.raises(prices.PageError):
            prices.extract_price(html, 'https://shop.example.com/p')


def test_live_path_stores_source_hash():
    html = product_html({'price': '20', 'priceCurrency': 'CNY'})
    def fetch(url, **kwargs):
        return page(url, '', 404) if url.endswith('/robots.txt') else page(url, html)
    result = prices.collect_price('https://shop.example.com/p', prices.PublicReader(fetch))
    assert result['evidence']['html_sha256'] == hashlib.sha256(html.encode()).hexdigest()
    assert result['source_url'] == 'https://shop.example.com/p'


def test_manual_records_audit_history_and_price_comparison(monkeypatch, temp_db):
    client = TestClient(app)
    product = create_product(client, reference_price='100.00', comparable=True, sku_note='同规格无优惠')
    url = f"/api/commerce/competitors/{product['id']}/manual-price"
    assert client.post(url, json={'price': '80.10', 'note': '人工核对同规格公开价'}).status_code == 201
    result = client.get('/api/commerce/overview').json()['competitors'][0]
    assert result['difference'] == '-19.90' and result['latest']['evidence']['recorded_by'] == 'user_admin'
    assert client.post(url, json={'price': '75', 'currency': 'USD', 'note': '另一个币种的展示价格'}).status_code == 201
    assert client.get('/api/commerce/overview').json()['competitors'][0]['difference'] is None
    assert len(client.get(f"/api/commerce/competitors/{product['id']}/history").json()) == 2
    for invalid in ('-1', 'NaN', 'Infinity', ''):
        assert client.post(url, json={'price': invalid, 'note': '不可用的价格'}).status_code == 422


def test_failed_capture_preserves_success_as_explicit_history(monkeypatch, temp_db):
    client = TestClient(app)
    product = create_product(client, reference_price='100', comparable=True, sku_note='同规格')
    client.post(f"/api/commerce/competitors/{product['id']}/manual-price", json={'price': '80', 'note': '先前人工核对记录'})
    monkeypatch.setattr(service, 'collect_price', lambda url, reader: {'status': 'restricted', 'source_url': url, 'note': '验证页面'})
    assert client.post('/api/commerce/prices/capture', json={'competitor_ids': [product['id']]}).status_code == 202
    assert process_next_job()
    result = client.get('/api/commerce/overview').json()
    row = result['competitors'][0]
    assert row['latest']['price'] is None and row['latest']['status'] == 'restricted'
    assert row['last_success']['price'] == '80' and row['difference'] is None
    assert result['jobs'][0]['status'] == 'failed'


def test_multi_product_batch_partial_success_and_disabled_targets(monkeypatch, temp_db):
    client = TestClient(app)
    a = create_product(client)
    b = create_product(client, url='https://other.example.com/p')
    monkeypatch.setattr(service, 'collect_price', lambda url, reader: {'status': 'ok', 'price': '20', 'currency': 'CNY', 'source_url': url} if 'shop.' in url else {'status': 'not_found', 'source_url': url})
    job = client.post('/api/commerce/prices/capture', json={'competitor_ids': [a['id'], b['id']]}).json()
    assert process_next_job()
    result = client.get(job['poll_url']).json()
    assert result['status'] == 'partial_success' and result['output']['captured'] == 1
    client.patch(f"/api/commerce/competitors/{a['id']}", json={'enabled': False})
    assert client.post('/api/commerce/prices/capture', json={'competitor_ids': [a['id']]}).status_code == 404


def test_normalized_marketplace_links_deduplicate_tracking_parameters():
    client = TestClient(app)
    create_product(client, url='https://item.taobao.com/item.htm?id=123&spm=tracking')
    assert client.post('/api/commerce/competitors', json={'label': '重复', 'url': 'https://item.taobao.com/item.htm?spm=another&id=123'}).status_code == 409


def test_commerce_requires_admin_identity(monkeypatch):
    client = TestClient(app)
    monkeypatch.setenv('ADMIN_TOKEN', 'test-admin')
    assert client.get('/api/commerce/overview').status_code == 401
    monkeypatch.setattr('app.main.get_session_user', lambda *a: {'id': 'staff', 'role': 'user', 'username': 'staff'})
    assert client.get('/api/commerce/overview').status_code == 403


def test_environment_values_never_in_api_or_database(monkeypatch, temp_db):
    credentials(monkeypatch)
    client = TestClient(app)
    create_shop(client)
    content = client.get('/api/commerce/overview').text
    with temp_db.get_conn() as conn:
        if getattr(conn, 'postgres', False):
            from app.pg_runtime import TABLES
            dump = '\n'.join(str(row) for table in TABLES for row in conn.execute(f'SELECT * FROM "{table}"'))
        else:
            dump = '\n'.join(conn.iterdump())
    for secret in ('test-secret', 'test-session', 'test-key'):
        assert secret not in content and secret not in dump


def test_connection_rename_preserves_snapshot_but_identity_change_resets_it(monkeypatch, temp_db):
    credentials(monkeypatch)
    client = TestClient(app)
    shop = create_shop(client)
    monkeypatch.setattr(service, 'TaobaoClient', lambda _: Catalog())
    client.post(f"/api/commerce/shops/{shop['id']}/sync")
    assert process_next_job()
    before = client.get(f"/api/commerce/shops/{shop['id']}/inventory").json()['shop']
    renamed = client.put(f"/api/commerce/shops/{shop['id']}", json={'name': '仅修改店名', 'platform': 'tmall'}).json()
    assert renamed['snapshot_id'] == before['snapshot_id'] and renamed['last_sync_at'] == before['last_sync_at']
    assert renamed['last_status'] == 'success'
    changed = client.put(f"/api/commerce/shops/{shop['id']}", json={
        'name': '另一店铺', 'platform': 'tmall', 'session_env': 'TAOBAO_OTHER_SESSION',
    }).json()
    assert all(changed[k] is None for k in ('snapshot_id', 'last_sync_at', 'last_attempt_at', 'last_run_id'))
    assert changed['last_status'] == 'not_connected'
    assert client.get(f"/api/commerce/shops/{shop['id']}/inventory").json()['rows'] == []
    with temp_db.get_conn() as conn:
        assert conn.execute('SELECT count(*) FROM commerce_inventory_snapshots').fetchone()[0] == 1


def test_inventory_search_accepts_sku_id(monkeypatch, temp_db):
    credentials(monkeypatch)
    client = TestClient(app)
    shop = create_shop(client)
    monkeypatch.setattr(service, 'TaobaoClient', lambda _: Catalog())
    client.post(f"/api/commerce/shops/{shop['id']}/sync")
    assert process_next_job()
    result = client.get(f"/api/commerce/shops/{shop['id']}/inventory?q=301").json()
    assert result['total'] == 1 and result['rows'][0]['sku_id'] == '301'


def test_interrupted_inventory_recovers_queue_run_and_shop_without_erasing_snapshot(monkeypatch, temp_db):
    credentials(monkeypatch)
    client = TestClient(app)
    shop = create_shop(client)
    monkeypatch.setattr(service, 'TaobaoClient', lambda _: Catalog())
    client.post(f"/api/commerce/shops/{shop['id']}/sync")
    assert process_next_job()
    snapshot = client.get(f"/api/commerce/shops/{shop['id']}/inventory").json()['shop']['snapshot_id']
    class Crash:
        def call(self, *args, **kwargs):
            raise SystemExit('simulated worker termination')
    monkeypatch.setattr(service, 'TaobaoClient', lambda _: Crash())
    queued = client.post(f"/api/commerce/shops/{shop['id']}/sync").json()
    with pytest.raises(SystemExit):
        process_next_job()
    job = client.get(queued['poll_url']).json()
    assert job['workflow_run_id'] and job['status'] == 'running'
    with temp_db.get_conn() as conn:
        conn.execute("UPDATE task_queue SET lease_expires_at='2000-01-01' WHERE id=?", (job['id'],))
        assert task_queue.recover_expired_tasks(conn) == 1
        run = conn.execute('SELECT * FROM workflow_runs WHERE id=?', (job['workflow_run_id'],)).fetchone()
        assert run['status'] == 'failed' and run['ended_at']
    stock = client.get(f"/api/commerce/shops/{shop['id']}/inventory").json()
    assert stock['shop']['last_status'] == 'failed' and '租约过期' in stock['shop']['last_error']
    assert stock['shop']['snapshot_id'] == snapshot and stock['total'] == 3
    assert client.post(f"/api/commerce/shops/{shop['id']}/sync").status_code == 202


def test_disabling_shop_during_network_read_cannot_publish_snapshot(monkeypatch, temp_db):
    credentials(monkeypatch)
    client = TestClient(app)
    shop = create_shop(client)
    class DisableDuringRead(Catalog):
        def call(self, method, **params):
            with temp_db.get_conn() as other:
                other.execute('UPDATE commerce_shops SET enabled=0 WHERE id=?', (shop['id'],))
            return super().call(method, **params)
    monkeypatch.setattr(service, 'TaobaoClient', lambda _: DisableDuringRead())
    job = client.post(f"/api/commerce/shops/{shop['id']}/sync").json()
    assert process_next_job()
    result = client.get(job['poll_url']).json()
    assert result['status'] == 'failed' and result['workflow_run_id'] == result['output']['workflow_run_id']
    stock = client.get(f"/api/commerce/shops/{shop['id']}/inventory").json()
    assert stock['shop']['last_status'] == 'failed' and stock['shop']['snapshot_id'] is None


@pytest.mark.parametrize('checked_at', ['2026-10-13T11:59:59+08:00', '2026-10-14T12:00:01+08:00', 'invalid', '2026-10-14T11:00:00'])
def test_old_future_or_invalid_price_is_never_used_for_comparison(monkeypatch, temp_db, checked_at):
    client = TestClient(app)
    product = create_product(client, comparable=True, sku_note='同规格', reference_price='100')
    record = client.post(f"/api/commerce/competitors/{product['id']}/manual-price", json={'price': '80', 'note': '同规格人工价格'}).json()
    with temp_db.get_conn() as conn:
        conn.execute('UPDATE commerce_price_observations SET checked_at=? WHERE id=?', (checked_at, record['id']))
    monkeypatch.setattr(service, 'now_iso', lambda: '2026-10-14T12:00:00+08:00')
    result = client.get('/api/commerce/overview').json()['competitors'][0]
    assert result['difference'] is None and result['latest']['stale']
    assert '24小时' in result['comparison_reason'] and result['latest']['price'] == '80'


def test_spec_change_keeps_history_but_requires_new_price(monkeypatch, temp_db):
    client = TestClient(app)
    product = create_product(client, comparable=True, sku_note='单瓶500ml', reference_price='100')
    client.post(f"/api/commerce/competitors/{product['id']}/manual-price", json={'price': '80', 'note': '核对单瓶500ml价格'})
    update = {'label': '测试商品', 'url': product['url'], 'sku_note': '两瓶1000ml', 'reference_price': '100', 'comparable': True}
    row = client.put(f"/api/commerce/competitors/{product['id']}", json=update).json()
    assert row['difference'] is None and '规格条件已变更' in row['comparison_reason']
    assert row['latest']['sku_note'] == '单瓶500ml'
    client.post(f"/api/commerce/competitors/{product['id']}/manual-price", json={'price': '90', 'note': '核对两瓶1000ml价格'})
    row = client.get('/api/commerce/overview').json()['competitors'][0]
    assert row['difference'] == '-10' and row['latest']['sku_note'] == '两瓶1000ml'


def test_spec_edit_during_capture_cannot_relabel_old_quote(monkeypatch, temp_db):
    client = TestClient(app)
    product = create_product(client, comparable=True, sku_note='旧规格', reference_price='100')
    def change_spec(url, reader):
        with temp_db.get_conn() as other:
            other.execute('UPDATE commerce_competitors SET sku_note=? WHERE id=?', ('新规格', product['id']))
        return {'status': 'ok', 'price': '80', 'currency': 'CNY', 'source_url': url}
    monkeypatch.setattr(service, 'collect_price', change_spec)
    client.post('/api/commerce/prices/capture', json={'competitor_ids': [product['id']]})
    assert process_next_job()
    row = client.get('/api/commerce/overview').json()['competitors'][0]
    assert row['difference'] is None and row['latest']['sku_note'] == '旧规格'


def test_manual_practice_price_cannot_become_business_comparison(temp_db):
    client = TestClient(app)
    product = create_product(client, url='https://books.toscrape.com/catalogue/example/index.html',
                             comparable=True, sku_note='练习商品', reference_price='100', currency='GBP')
    client.post(f"/api/commerce/competitors/{product['id']}/manual-price", json={'price': '80', 'currency': 'GBP', 'note': '练习商品人工观察'})
    row = client.get('/api/commerce/overview').json()['competitors'][0]
    assert row['difference'] is None and '练习商品' in row['comparison_reason']


def test_schema_upgrade_is_idempotent_and_keeps_existing_data(temp_db):
    from tools.commerce.schema import ensure_schema
    client = TestClient(app)
    shop, product = create_shop(client), create_product(client)
    client.post(f"/api/commerce/competitors/{product['id']}/manual-price", json={'price': '80', 'note': '旧版记录保留'})
    with temp_db.get_conn() as conn:
        conn.execute('ALTER TABLE commerce_shops DROP COLUMN last_run_id')
        conn.execute('ALTER TABLE commerce_price_observations DROP COLUMN sku_note')
        ensure_schema(conn)
        ensure_schema(conn)
        assert conn.execute('SELECT id FROM commerce_shops').fetchone()['id'] == shop['id']
        record = conn.execute('SELECT price,sku_note FROM commerce_price_observations').fetchone()
        assert record['price'] == '80' and record['sku_note'] == ''


@pytest.mark.parametrize('value', ['0e-1000000', '0e1000000', '1' * 100])
def test_price_input_is_bounded_before_decimal_formatting(value):
    with pytest.raises(taobao.CommerceError):
        taobao.money(value)
