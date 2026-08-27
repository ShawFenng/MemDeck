import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest

from memdeck.backends import build_backend
from memdeck.backends.base import AuthError, BackendError, NotFoundError
from memdeck.config import Config, Mem0Settings

API_KEY = "test-key-123"

MEMORIES = {
    "m1": {
        "id": "m1",
        "memory": "likes tea",
        "metadata": {"category": "preference"},
        "created_at": "2026-08-19T06:51:16.440734Z",
        "updated_at": "2026-08-19T06:51:16.440734Z",
        "user_id": "u1",
        "agent_id": "a1",
        "hash": "h1",
    },
    "m2": {
        "id": "m2",
        "memory": "no tz info",
        "metadata": {},
        "created_at": "2026-08-18T08:00:00",
        "updated_at": "2026-08-18T08:00:00",
        "user_id": "u1",
    },
}


class MockMem0(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_auth(self):
        if self.headers.get("Authorization") != f"Bearer {API_KEY}":
            self._json({"error": "unauthorized"}, 401)
            return False
        return True

    def do_GET(self):
        if not self._check_auth():
            return
        path = self.path.split("?", 1)[0]
        if path.startswith("/v1/memories/search"):
            q = self.path.split("query=")[1].split("&")[0]
            hits = [m for m in MEMORIES.values() if q.lower() in m["memory"].lower()]
            self._json({"results": hits})
        elif path in ("/v1/memories", "/v1/memories/"):
            self._json({"results": list(MEMORIES.values()), "total": len(MEMORIES)})
        elif path.startswith("/v1/memories/"):
            mem_id = path.rsplit("/", 1)[1]
            if mem_id in MEMORIES:
                self._json(MEMORIES[mem_id])
            else:
                self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._check_auth():
            return
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length))
        assert "messages" in body  # mem0 wire format
        new = {
            "id": "m3",
            "memory": body["messages"][0]["content"],
            "metadata": {},
            "created_at": "2026-08-20T00:00:00Z",
            "updated_at": "2026-08-20T00:00:00Z",
        }
        self._json({"results": [new]})

    def do_PUT(self):
        if not self._check_auth():
            return
        mem_id = self.path.rstrip("/").rsplit("/", 1)[1]
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length))
        MEMORIES[mem_id]["memory"] = body["memory"]
        MEMORIES[mem_id]["metadata"] = body.get("metadata", {})
        self._json(MEMORIES[mem_id])

    def do_DELETE(self):
        if not self._check_auth():
            return
        self._json({"ok": True})


class RedirectingMem0(MockMem0):
    """Volcengine-style gateway: 307s slash-less PUT/DELETE to the slash form.

    urllib only auto-follows redirects for GET/HEAD, so the adapter must
    follow non-GET redirects itself or update/delete break with
    'mem0 HTTP 307'."""

    def _maybe_redirect(self):
        if self.path.endswith("/"):
            return False
        self.send_response(307)
        self.send_header("Location", self.path + "/")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def do_PUT(self):
        if not self._maybe_redirect():
            super().do_PUT()

    def do_DELETE(self):
        if not self._maybe_redirect():
            super().do_DELETE()


class HeaderCapture(BaseHTTPRequestHandler):
    """Records requests and echoes a canned memory document."""

    seen_headers: ClassVar[list[dict]] = []

    def log_message(self, *a):
        pass

    def do_PUT(self):
        HeaderCapture.seen_headers.append(dict(self.headers))
        self._json({"id": "m1", "memory": "ok"}, 200)

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class DeadMem0(BaseHTTPRequestHandler):
    """Accepts the connection, then drops it before sending any response."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.connection.close()  # close without a response -> RemoteDisconnected


@pytest.fixture
def mem0_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockMem0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def redirecting_mem0_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectingMem0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def backend(mem0_url):
    return build_backend(Config(mem0=Mem0Settings(host=mem0_url, api_key=API_KEY)))


def test_capabilities(mem0_url):
    caps = backend(mem0_url).capabilities()
    assert caps.semantic_search and caps.create and caps.update and caps.delete
    assert not caps.server_side_filters


def test_list_parses_z_suffix_utc(mem0_url):
    page = backend(mem0_url).list_memories(page=1, page_size=50)
    m1 = next(r for r in page.items if r.id == "m1")
    assert m1.created_at.utcoffset().total_seconds() == 0
    assert m1.content == "likes tea" and m1.hash == "h1"


def test_naive_timestamp_assumed_utc(mem0_url):
    page = backend(mem0_url).list_memories(page=1, page_size=50)
    m2 = next(r for r in page.items if r.id == "m2")
    assert m2.created_at.utcoffset().total_seconds() == 0


def test_get_not_found(mem0_url):
    with pytest.raises(NotFoundError):
        backend(mem0_url).get_memory("missing")


def test_bad_key_raises_auth_error(mem0_url):
    be = build_backend(Config(mem0=Mem0Settings(host=mem0_url, api_key="wrong")))
    with pytest.raises(AuthError):
        be.list_memories()


def test_unreachable_raises_backend_error():
    be = build_backend(Config(mem0=Mem0Settings(host="http://127.0.0.1:1", api_key="k")))
    with pytest.raises(BackendError):
        be.list_memories()


def test_read_phase_failure_raises_backend_error():
    server = ThreadingHTTPServer(("127.0.0.1", 0), DeadMem0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        be = build_backend(Config(mem0=Mem0Settings(host=url, api_key="k")))
        with pytest.raises(BackendError):
            be.list_memories()
    finally:
        server.shutdown()
        server.server_close()


def test_search_and_create(mem0_url):
    be = backend(mem0_url)
    hits = be.search_memories(query="tea")
    assert [r.id for r in hits] == ["m1"]
    created = be.create_memory(content="new fact", user_id="u1")
    assert created[0].content == "new fact"


def test_update_and_delete(mem0_url):
    be = backend(mem0_url)
    updated = be.update_memory("m1", content="likes coffee", metadata={"category": "preference"})
    assert updated.content == "likes coffee"
    be.delete_memory("m1")


def test_update_and_delete_follow_307_redirect(redirecting_mem0_url):
    be = backend(redirecting_mem0_url)
    updated = be.update_memory("m1", content="likes coffee", metadata={})
    assert updated.content == "likes coffee"
    be.delete_memory("m1")


def test_cross_host_redirect_drops_authorization():
    target = ThreadingHTTPServer(("127.0.0.1", 0), HeaderCapture)
    threading.Thread(target=target.serve_forever, daemon=True).start()
    redirect_target = f"http://127.0.0.1:{target.server_address[1]}/v1/memories/m1/"

    class CrossHostRedirect(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_PUT(self):
            self.send_response(307)
            self.send_header("Location", redirect_target)
            self.send_header("Content-Length", "0")
            self.end_headers()

    redirector = ThreadingHTTPServer(("127.0.0.1", 0), CrossHostRedirect)
    threading.Thread(target=redirector.serve_forever, daemon=True).start()
    try:
        be = build_backend(
            Config(
                mem0=Mem0Settings(
                    host=f"http://127.0.0.1:{redirector.server_address[1]}", api_key=API_KEY
                )
            )
        )
        updated = be.update_memory("m1", content="x", metadata={})
        assert updated.content == "ok"
        assert HeaderCapture.seen_headers, "target server saw no request"
        assert all("Authorization" not in h for h in HeaderCapture.seen_headers), (
            "Authorization must not leak to a different host"
        )
    finally:
        redirector.shutdown()
        redirector.server_close()
        target.shutdown()
        target.server_close()
