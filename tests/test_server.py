import http.client
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

from fake_backend import FakeBackend
from memdeck.backends.base import BackendError, MemoryRecord
from memdeck.config import Config, Mem0Settings
from memdeck.server import AppState, MemDeckServer


def make_record(id_="1", content="hello", category=None):
    meta = {"category": category} if category else {}
    return MemoryRecord(
        id=id_,
        content=content,
        metadata=meta,
        created_at=datetime(2026, 8, 19, tzinfo=timezone.utc),
        user_id="u1",
    )


class ServerFixture:
    def __init__(
        self, records=None, configured=True, force_setup=False, tmp=None, backend_factory=None
    ):
        from fake_backend import FakeBackend

        self.records = records if records is not None else [make_record()]
        cfg = (
            Config(mem0=Mem0Settings(host="https://example", api_key="secret-key-123"))
            if configured
            else Config()
        )
        self.state = AppState(
            config=cfg,
            config_file=tmp or Path("/tmp/memdeck-test-config.json"),
            backend_factory=backend_factory or (lambda: FakeBackend(self.records)),
            force_setup=force_setup,
        )
        self.server = MemDeckServer(("127.0.0.1", 0), self.state)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read().decode()
        conn.close()
        return resp.status, data


@pytest.fixture
def srv():
    f = ServerFixture()
    yield f
    f.close()


def test_get_config_reports_capabilities_and_no_secret(srv):
    status, data = srv.request("GET", "/api/config")
    assert status == 200
    cfg = json.loads(data)
    assert cfg["backend"] == "fake"
    assert cfg["capabilities"]["semantic_search"] is True
    assert cfg["user_id"] == "u1"
    assert "secret-key-123" not in data


def test_get_config_user_id_fallback_degrades_on_backend_error():
    from fake_backend import FakeBackend

    class BrokenListBackend(FakeBackend):
        def list_memories(self, **kwargs):
            raise BackendError("boom")

    f = ServerFixture(backend_factory=lambda: BrokenListBackend())
    try:
        status, data = f.request("GET", "/api/config")
    finally:
        f.close()
    assert status == 200
    assert json.loads(data)["user_id"] is None


def test_list_memories_envelope(srv):
    status, data = srv.request("GET", "/api/memories?page=1&page_size=10")
    assert status == 200
    payload = json.loads(data)
    assert payload["total"] == 1
    assert payload["results"][0]["content"] == "hello"
    assert payload["results"][0]["created_at"].startswith("2026-08-19T")


def test_get_single_memory(srv):
    status, data = srv.request("GET", "/api/memories/1")
    assert status == 200
    assert json.loads(data)["content"] == "hello"


def test_non_integer_page_param_400(srv):
    status, data = srv.request("GET", "/api/memories?page=abc")
    assert status == 400
    assert "error" in json.loads(data)


def test_non_object_json_body_400(srv):
    status, data = srv.request("POST", "/api/memories", "[1]", {"Content-Type": "application/json"})
    assert status == 400
    assert "error" in json.loads(data)


def test_bad_utf8_body_400(srv):
    status, data = srv.request(
        "POST", "/api/memories", b"\xff\xfe", {"Content-Type": "application/json"}
    )
    assert status == 400
    assert "error" in json.loads(data)


def test_get_missing_memory_404(srv):
    status, _ = srv.request("GET", "/api/memories/nope")
    assert status == 404


def test_post_creates_memory(srv):
    body = json.dumps({"content": "created", "user_id": "u1"})
    status, data = srv.request("POST", "/api/memories", body, {"Content-Type": "application/json"})
    assert status == 200
    assert json.loads(data)["results"][0]["content"] == "created"


def test_put_updates_memory(srv):
    body = json.dumps({"content": "edited", "metadata": {}})
    status, data = srv.request("PUT", "/api/memories/1", body, {"Content-Type": "application/json"})
    assert status == 200
    assert json.loads(data)["content"] == "edited"


def test_delete_memory(srv):
    status, _ = srv.request("DELETE", "/api/memories/1", None, {"Content-Type": "application/json"})
    assert status == 200


def test_search(srv):
    status, data = srv.request("GET", "/api/search?q=hello")
    assert status == 200
    assert len(json.loads(data)["results"]) == 1


def test_unknown_route_404(srv):
    status, _ = srv.request("GET", "/api/nothing")
    assert status == 404


def test_bad_host_header_403(srv):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port)
    conn.putrequest("GET", "/api/config", skip_host=True)
    conn.putheader("Host", "evil.example.com")
    conn.endheaders()
    resp = conn.getresponse()
    assert resp.status == 403
    conn.close()


def test_localhost_host_accepted(srv):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port)
    conn.putrequest("GET", "/api/config", skip_host=True)
    conn.putheader("Host", f"localhost:{srv.port}")
    conn.endheaders()
    resp = conn.getresponse()
    assert resp.status == 200
    conn.close()


def test_cross_origin_mutation_403(srv):
    body = json.dumps({"content": "x"})
    status, _ = srv.request(
        "POST",
        "/api/memories",
        body,
        {
            "Content-Type": "application/json",
            "Origin": "http://evil.example.com",
        },
    )
    assert status == 403


def test_same_origin_mutation_allowed(srv):
    body = json.dumps({"content": "x"})
    status, _ = srv.request(
        "POST",
        "/api/memories",
        body,
        {
            "Content-Type": "application/json",
            "Origin": f"http://localhost:{srv.port}",
        },
    )
    assert status == 200


def test_cross_site_fetch_metadata_403(srv):
    body = json.dumps({"content": "x"})
    status, _ = srv.request(
        "POST",
        "/api/memories",
        body,
        {
            "Content-Type": "application/json",
            "Sec-Fetch-Site": "cross-site",
        },
    )
    assert status == 403


def test_mutation_requires_json_content_type(srv):
    status, _ = srv.request("POST", "/api/memories", "content=x", {"Content-Type": "text/plain"})
    assert status == 403


def test_no_cors_headers_in_response(srv):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port)
    conn.request("GET", "/api/config")
    resp = conn.getresponse()
    assert "access-control-allow-origin" not in {k.lower() for k, _ in resp.getheaders()}
    conn.close()


def test_setup_status_when_unconfigured(tmp_path):
    f = ServerFixture(configured=False, tmp=tmp_path / "config.json")
    try:
        status, data = f.request("GET", "/api/setup/status")
        assert status == 200
        payload = json.loads(data)
        assert payload["needed"] is True
        assert payload["backends"] == ["mem0", "openmemory", "openmemory-pg"]
        assert "api_key" not in json.dumps(payload)
    finally:
        f.close()


def test_setup_status_when_configured(srv):
    _, data = srv.request("GET", "/api/setup/status")
    assert json.loads(data)["needed"] is False


def test_setup_complete_gated_when_configured(srv):
    body = json.dumps({"backend": "mem0", "host": "https://x", "api_key": "k2"})
    status, _ = srv.request(
        "POST", "/api/setup/complete", body, {"Content-Type": "application/json"}
    )
    assert status == 403


def test_config_update_when_configured(tmp_path, monkeypatch):
    """The in-app settings form saves via /api/config/update, which works on an
    already-configured instance and keeps secrets the browser never sees."""
    import memdeck.server as server_mod

    monkeypatch.setattr(server_mod, "build_backend", lambda cfg: FakeBackend())
    f = ServerFixture(configured=True, tmp=tmp_path / "config.json")
    try:
        body = json.dumps(
            {"backend": "mem0", "host": "https://new-host", "user_id": "u2"}
        )  # no api_key: keep the stored one
        status, _ = f.request(
            "POST", "/api/config/update", body, {"Content-Type": "application/json"}
        )
        assert status == 200
        assert f.state.config.mem0.host == "https://new-host"
        assert f.state.config.mem0.user_id == "u2"
        assert f.state.config.mem0.api_key == "secret-key-123"  # preserved
        saved = json.loads((tmp_path / "config.json").read_text())
        assert saved["mem0"]["api_key"] == "secret-key-123"
        # First-run complete stays gated; update is not.
        status, _ = f.request(
            "POST", "/api/setup/complete", body, {"Content-Type": "application/json"}
        )
        assert status == 403
        # The probe endpoint is also usable from the settings form.
        status, _ = f.request("POST", "/api/setup/test", body, {"Content-Type": "application/json"})
        assert status == 200
    finally:
        f.close()


def test_config_update_requires_complete_config(tmp_path, monkeypatch):
    import memdeck.server as server_mod

    monkeypatch.setattr(server_mod, "build_backend", lambda cfg: FakeBackend())
    f = ServerFixture(configured=True, tmp=tmp_path / "config.json")
    try:
        body = json.dumps({"backend": "mem0", "host": "", "api_key": ""})
        status, _ = f.request(
            "POST", "/api/config/update", body, {"Content-Type": "application/json"}
        )
        assert status == 400
    finally:
        f.close()


def test_setup_complete_writes_config_and_reloads(tmp_path, monkeypatch):
    import memdeck.server as server_mod

    # The wizard probes the real backend; substitute a fake so no server is needed.
    monkeypatch.setattr(server_mod, "build_backend", lambda cfg: FakeBackend())
    f = ServerFixture(configured=False, tmp=tmp_path / "config.json")
    try:
        body = json.dumps(
            {
                "backend": "mem0",
                "host": "https://real",
                "api_key": "new-key",
                "user_id": "u9",
                "agent_id": "a9",
                "category_key": "__strategy__",
            }
        )
        status, data = f.request(
            "POST", "/api/setup/complete", body, {"Content-Type": "application/json"}
        )
        assert status == 200
        import stat as stat_m

        assert (tmp_path / "config.json").exists()
        assert stat_m.S_IMODE((tmp_path / "config.json").stat().st_mode) == 0o600
        assert f.state.configured() is True
        assert f.state.config.ui.category_key == "__strategy__"
        # gating flips on after configuration
        status, _ = f.request(
            "POST", "/api/setup/complete", body, {"Content-Type": "application/json"}
        )
        assert status == 403
        # secret never echoed
        status, data = f.request("GET", "/api/config")
        assert "new-key" not in data
    finally:
        f.close()


def test_setup_probe_passes_user_id(tmp_path, monkeypatch):
    """Hosted mem0 variants reject listing without an identifier; the wizard
    probe must forward the user-supplied user_id."""
    import memdeck.server as server_mod

    seen = {}

    class RecordingBackend(FakeBackend):
        def list_memories(self, **kwargs):
            seen["user_id"] = kwargs.get("user_id")
            return super().list_memories(**kwargs)

    monkeypatch.setattr(server_mod, "build_backend", lambda cfg: RecordingBackend())
    f = ServerFixture(configured=False, tmp=tmp_path / "config.json")
    try:
        body = json.dumps(
            {"backend": "mem0", "host": "https://real", "api_key": "k", "user_id": "u9"}
        )
        status, _ = f.request("POST", "/api/setup/test", body, {"Content-Type": "application/json"})
        assert status == 200
        assert seen["user_id"] == "u9"
    finally:
        f.close()


def test_index_served_as_html(srv):
    status, data = srv.request("GET", "/")
    assert status == 200
    assert "<!DOCTYPE html>" in data


def test_js_asset_served(srv):
    status, _ = srv.request("GET", "/app.js")
    assert status == 200


def test_css_content_type(srv):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port)
    conn.request("GET", "/style.css")
    resp = conn.getresponse()
    assert resp.getheader("Content-Type", "").startswith("text/css")
    conn.close()


def test_unknown_static_path_404(srv):
    status, _ = srv.request("GET", "/../etc/passwd")
    assert status == 404
