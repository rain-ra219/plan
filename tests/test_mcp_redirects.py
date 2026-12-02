"""Exercise MCP redirect policy over loopback HTTP with synthetic credentials only."""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import mcp_client


TOKEN = 'synthetic-mcp-redirect-token'
SESSION = 'synthetic-mcp-redirect-session'


@contextmanager
def server(handler):
    instance = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=lambda: instance.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield instance
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=2)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def payload(self):
        return json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))))

    def reply(self, request_id):
        raw = json.dumps({'jsonrpc': '2.0', 'id': request_id, 'result': {'ok': True}}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def redirect(self, code, location):
        self.send_response(code)
        self.send_header('Location', location)
        self.send_header('Content-Length', '0')
        self.end_headers()


def call(endpoint):
    return mcp_client.call_json_rpc(endpoint, 'tools/call',
        {'name': 'synthetic_lookup', 'arguments': {'order_no': 'SYNTHETIC-ORDER'}},
        timeout=2, protocol_mode='modern', protocol_version=mcp_client.MCP_PROTOCOL_VERSION,
        auth_token=TOKEN, session={'id': SESSION})


@pytest.mark.parametrize('code', [301, 302, 303, 307, 308])
def test_cross_port_redirect_never_reaches_destination(code):
    state = {'foreign_calls': []}

    class Destination(Handler):
        def do_GET(self):
            state['foreign_calls'].append(dict(self.headers))
            self.reply(state['id'])

        def do_POST(self):
            self.payload()
            self.do_GET()

    with server(Destination) as destination:
        class Origin(Handler):
            def do_POST(self):
                state['id'] = self.payload()['id']
                self.redirect(code, f'http://127.0.0.1:{destination.server_port}/foreign')

        with server(Origin) as origin:
            with pytest.raises(mcp_client.McpClientError, match='跨源重定向') as error:
                call(f'http://127.0.0.1:{origin.server_port}/mcp')
    assert state['foreign_calls'] == []
    assert TOKEN not in str(error.value) and SESSION not in str(error.value)


@pytest.mark.parametrize('target', ['hostname', 'scheme', 'credentials'])
def test_changed_origin_or_redirect_credentials_are_rejected(target):
    calls = []

    class Origin(Handler):
        def do_POST(self):
            payload = self.payload()
            if self.path == '/mcp':
                locations = {
                    'hostname': f'http://localhost:{self.server.server_port}/foreign',
                    'scheme': f'https://127.0.0.1:{self.server.server_port}/foreign',
                    'credentials': f'http://synthetic-user:synthetic-pass@127.0.0.1:{self.server.server_port}/foreign',
                }
                self.redirect(302, locations[target])
            else:
                calls.append(dict(self.headers))
                self.reply(payload['id'])

        def do_GET(self):
            calls.append(dict(self.headers))
            self.reply('unused')

    with server(Origin) as origin:
        with pytest.raises(mcp_client.McpClientError, match='跨源重定向'):
            call(f'http://127.0.0.1:{origin.server_port}/mcp')
    assert calls == []


@pytest.mark.parametrize('code', [301, 302, 303, 307, 308])
def test_same_origin_redirect_keeps_authorized_mcp_response_working(code):
    state = {'received': []}

    class Origin(Handler):
        def do_POST(self):
            payload = self.payload()
            if self.path == '/entry':
                state['payload'] = payload
                self.redirect(code, '/mcp')
            else:
                state['received'].append((self.command, dict(self.headers), payload))
                self.reply(payload['id'])

        def do_GET(self):
            state['received'].append((self.command, dict(self.headers), None))
            self.reply(state['payload']['id'])

    with server(Origin) as origin:
        assert call(f'http://127.0.0.1:{origin.server_port}/entry') == {'ok': True}
    assert len(state['received']) == 1
    method, headers, payload = state['received'][0]
    assert headers['Authorization'] == f'Bearer {TOKEN}'
    assert headers['Mcp-Session-Id'] == SESSION
    if code in {307, 308}:
        assert method == 'POST' and payload == state['payload']
