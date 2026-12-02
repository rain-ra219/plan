from __future__ import annotations

import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tools.model_provider.service import ModelProviderError, post_json


@contextmanager
def local_server(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("redirect_code", [302, 307, 308])
@pytest.mark.parametrize("changed_origin", ["hostname", "port"])
def test_model_post_rejects_cross_origin_before_sending_credentials_or_prompt(redirect_code, changed_origin):
    target_requests = []
    destination = ""

    class Handler(BaseHTTPRequestHandler):
        def handle_request(self):
            content = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self.path == "/redirect":
                self.send_response(redirect_code)
                self.send_header("Location", destination)
            else:
                target_requests.append((self.headers.get("Authorization"), content))
                self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        do_POST = handle_request
        do_GET = handle_request

        def log_message(self, *args):
            pass

    with local_server(Handler) as source, local_server(Handler) as target:
        destination = (
            f"http://localhost:{source.server_port}/target" if changed_origin == "hostname"
            else f"http://127.0.0.1:{target.server_port}/target"
        )
        with pytest.raises(ModelProviderError) as error:
            post_json(f"http://127.0.0.1:{source.server_port}/redirect", {"prompt": "synthetic-private-prompt"}, "synthetic-secret-key", "bearer")
    assert target_requests == []
    assert "synthetic-secret-key" not in str(error.value)
    assert "synthetic-private-prompt" not in str(error.value)


def test_model_post_keeps_existing_same_origin_redirect_and_authentication():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def handle_request(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            received.append((self.path, self.headers.get("Authorization")))
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/result")
            else:
                self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        do_POST = handle_request
        do_GET = handle_request

        def log_message(self, *args):
            pass

    with local_server(Handler) as server:
        assert post_json(f"http://127.0.0.1:{server.server_port}/redirect", {}, "synthetic-secret-key", "bearer") == b"{}"
    assert received == [("/redirect", "Bearer synthetic-secret-key"), ("/result", "Bearer synthetic-secret-key")]
