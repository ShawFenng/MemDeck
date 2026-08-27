import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest

from memdeck.backends._mem0wire import http_json
from memdeck.backends.base import BackendError


class HeaderCapture(BaseHTTPRequestHandler):
    """Records request headers; echoes a canned JSON body."""

    seen: ClassVar[list[dict]] = []

    def log_message(self, *a):
        pass

    def do_PUT(self):
        HeaderCapture.seen.append(dict(self.headers))
        body = json.dumps({"id": "m1", "memory": "ok"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class CrossHostRedirector(BaseHTTPRequestHandler):
    """307s any request to a different port (thus a different origin)."""

    target: ClassVar[str] = ""

    def log_message(self, *a):
        pass

    def do_PUT(self):
        self.send_response(307)
        self.send_header("Location", CrossHostRedirector.target)
        self.send_header("Content-Length", "0")
        self.end_headers()


@pytest.fixture
def captured():
    HeaderCapture.seen = []
    target = ThreadingHTTPServer(("127.0.0.1", 0), HeaderCapture)
    threading.Thread(target=target.serve_forever, daemon=True).start()
    CrossHostRedirector.target = f"http://127.0.0.1:{target.server_address[1]}/x"
    redirector = ThreadingHTTPServer(("127.0.0.1", 0), CrossHostRedirector)
    threading.Thread(target=redirector.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{redirector.server_address[1]}"
    finally:
        redirector.shutdown()
        redirector.server_close()
        target.shutdown()
        target.server_close()


def test_cross_host_redirect_drops_all_auth_headers(captured):
    payload = http_json(
        "PUT",
        captured,
        headers={"Authorization": "Bearer tok", "X-API-Key": "kkk"},
        body={"a": 1},
    )
    assert payload["id"] == "m1"
    assert HeaderCapture.seen, "target server saw no request"
    for h in HeaderCapture.seen:
        # urllib title-cases outgoing header names, hence "X-api-key" here.
        assert "Authorization" not in h and "X-api-key" not in h, (
            f"auth headers must not leak cross-host: {h}"
        )


def test_redirect_loop_raises_backend_error():
    class Looper(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(307)
            self.send_header("Location", self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Looper)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(BackendError, match="redirect loop"):
            http_json("GET", f"http://127.0.0.1:{srv.server_address[1]}/loop")
    finally:
        srv.shutdown()
        srv.server_close()


def test_non_http_scheme_rejected():
    with pytest.raises(BackendError, match="must be http"):
        http_json("GET", "file:///etc/passwd")


def test_redirect_to_non_http_scheme_rejected():
    class FileRedirect(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(307)
            self.send_header("Location", "file:///etc/passwd")
            self.send_header("Content-Length", "0")
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), FileRedirect)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(BackendError, match="must be http"):
            http_json("GET", f"http://127.0.0.1:{srv.server_address[1]}/r")
    finally:
        srv.shutdown()
        srv.server_close()


def test_error_message_uses_dialect_name():
    from memdeck.backends.base import AuthError

    class Rejecting(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = json.dumps({"detail": "no"}).encode()
            self.send_response(401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Rejecting)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(AuthError, match="openmemory rejected the credentials"):
            http_json("GET", f"http://127.0.0.1:{srv.server_address[1]}/", name="openmemory")
    finally:
        srv.shutdown()
        srv.server_close()
