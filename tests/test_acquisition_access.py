from __future__ import annotations

from fastapi.testclient import TestClient

from app import database as db
from app.auth import hash_password
from app.main import app


def test_acquisition_requires_administrator_token(monkeypatch, temp_db):
    monkeypatch.setenv('ADMIN_TOKEN', 'acquisition-access-test-token')
    client = TestClient(app)
    assert client.get('/api/acquisition/overview').status_code == 401
    assert client.post('/api/acquisition/inquiries', json={}).status_code == 401
    allowed = client.get('/api/acquisition/overview', headers={'X-Admin-Token': 'acquisition-access-test-token'})
    assert allowed.status_code == 200
    assert 'metrics' in allowed.json()


def test_employee_cannot_read_or_change_acquisition_data(monkeypatch, temp_db):
    monkeypatch.setenv('APP_LOGIN_USERNAME', 'acquisition_admin')
    monkeypatch.setenv('APP_LOGIN_PASSWORD_HASH', hash_password('acquisition-admin-password'))
    monkeypatch.setenv('APP_SESSION_SECRET', 'acquisition-test-session-secret')
    monkeypatch.setenv('APP_COOKIE_SECURE', 'false')
    db.init_db()
    client = TestClient(app)
    assert client.post('/api/auth/login', json={
        'username': 'acquisition_admin', 'password': 'acquisition-admin-password',
    }).status_code == 200
    assert client.get('/api/acquisition/overview').status_code == 200
    created = client.post('/api/admin/users', json={
        'username': 'acquisition_reader', 'password': 'acquisition-reader-password', 'role': 'user',
    })
    assert created.status_code == 200
    client.post('/api/auth/logout')
    assert client.post('/api/auth/login', json={
        'username': 'acquisition_reader', 'password': 'acquisition-reader-password',
    }).status_code == 200
    for path in ('/api/acquisition/overview', '/api/acquisition/leads', '/api/acquisition/leads/example'):
        assert client.get(path).status_code == 403
    for path in ('/api/acquisition/contents', '/api/acquisition/inquiries', '/api/acquisition/leads/example/analyze'):
        assert client.post(path, json={}).status_code == 403
