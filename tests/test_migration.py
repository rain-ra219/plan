from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import migration

ROOT = '/api/migration'
ORIGIN = {'Origin': 'http://127.0.0.1:3000'}
PREPARE = {'source': '1062170408695', 'markup': 30, 'stockCap': 0, 'mediaAllowed': True}


@pytest.fixture
def client(monkeypatch):
    transport = Mock(return_value={'status': 'running', 'skuRulesVersion': 2, 'pendingReviews': []})
    monkeypatch.setattr(migration, 'worker', transport)
    return TestClient(app), transport


def test_prepare_always_requests_review_and_preserves_zero_stock(client):
    api, worker = client
    response = api.post(ROOT+'/prepare', json=PREPARE, headers=ORIGIN)
    assert response.status_code == 202
    worker.assert_called_once_with('', {**PREPARE, 'reviewMode': True, 'fixedStock': True})


@pytest.mark.parametrize('fields', [{'mediaAllowed': False}, {'reviewMode': False}, {'source': '../bad'}, {'stockCap': -1}])
def test_invalid_prepare_never_reaches_worker(client, fields):
    api, worker = client
    assert api.post(ROOT+'/prepare', json={**PREPARE, **fields}, headers=ORIGIN).status_code in {400, 422}
    worker.assert_not_called()


@pytest.mark.parametrize('decision', ['draft', 'submit'])
def test_review_needs_current_confirmation(client, decision):
    api, worker = client
    data = {'source': PREPARE['source'], 'decision': decision, 'confirmed': False}
    assert api.post(ROOT+'/review', json=data, headers=ORIGIN).status_code == 400
    worker.assert_not_called()
    data['confirmed'] = True
    assert api.post(ROOT+'/review', json=data, headers=ORIGIN).status_code == 202
    worker.assert_called_once_with('/review', data)


def test_auth_and_origin_checked_before_engine(client, monkeypatch):
    api, worker = client
    assert api.post(ROOT+'/prepare', json=PREPARE, headers={'Origin': 'https://example.org'}).status_code == 403
    monkeypatch.setenv('ADMIN_TOKEN', 'test-only')
    assert api.get(ROOT).status_code == 401
    worker.assert_not_called()


@pytest.mark.parametrize('endpoint', ['focus', 'check'])
def test_existing_review_actions_keep_product_id(client, endpoint):
    api, worker = client
    data = {'source': PREPARE['source']}
    assert api.post(ROOT+'/'+endpoint, json=data, headers=ORIGIN).status_code == 200
    worker.assert_called_once_with('/'+endpoint, data)


def test_cloud_mode_reports_local_requirement_without_calling_worker(client, monkeypatch):
    api, worker = client
    monkeypatch.setenv('PLAN_MIGRATION_MODE', 'local_only')
    assert api.get(ROOT).json()['status'] == 'local_only'
    assert api.post(ROOT+'/prepare', json=PREPARE, headers=ORIGIN).status_code == 409
    worker.assert_not_called()
