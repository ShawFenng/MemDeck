import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from memdeck.backends.base import AuthError, BackendError, NotFoundError
from memdeck.config import Mem0Settings

API_KEY = "test-key-123"

# Module-level store; reset per test via the `om` fixture.
MEMORIES: dict[str, dict] = {}


def reset_store():
    MEMORIES.clear()
    MEMORIES.update(
        {
            "m1": {
                "id": "m1",
                "memory": "likes tea",
                "metadata": {"category": "preference"},
                # OpenMemory emits +00:00 offsets, not the Z suffix.
                "created_at": "2026-08-26T08:23:04.511133+00:00",
                "updated_at": "2026-08-26T08:23:04.511133+00:00",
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
            "m3": {
                "id": "m3",
                "memory": "other user",
                "metadata": {},
                "created_at": "2026-08-17T08:00:00+00:00",
                "updated_at": "2026-08-17T08:00:00+00:00",
                "user_id": "u2",
            },
        }
    )


class MockOpenMemory(BaseHTTPRequestHandler):
    """OpenMemory dialect: X-API-Key auth, /memories paths, no pagination,
    POST /search with mandatory identifier filters, update-then-read-back."""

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
        if self.headers.get("X-API-Key") != API_KEY:
            self._json({"detail": "Authentication required."}, 401)
            return False
        return True

    def _body(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length))

    def do_GET(self):
        if not self._check_auth():
            return
        path, _, query = self.path.partition("?")
        if path == "/memories":
            params = urllib.parse.parse_qs(query)
            assert params.get("top_k") == ["1000"], "must request the full server cap"
            wanted = params.get("user_id", [None])[0]
            hits = [m for m in MEMORIES.values() if wanted in (None, m.get("user_id"))]
            self._json({"results": hits})  # note: no "total" in this dialect
        elif path.startswith("/memories/"):
            mem_id = path.rsplit("/", 1)[1]
            # Real OpenMemory answers missing ids with 200 + null (mem0's
            # Memory.get returns None), NOT 404 — model that faithfully.
            self._json(MEMORIES.get(mem_id))  # single object, not results-wrapped
        else:
            self._json({"detail": "not found"}, 404)

    def do_POST(self):
        if not self._check_auth():
            return
        if self.path == "/memories":
            body = self._body()
            assert "messages" in body, "create must speak the messages wire format"
            if not any(body.get(k) for k in ("user_id", "agent_id", "run_id")):
                self._json(
                    {
                        "detail": "At least one identifier (user_id, agent_id, run_id)"
                        " is required."
                    },
                    400,
                )
                return
            new = {
                "id": "m9",
                "memory": body["messages"][0]["content"],
                "metadata": body.get("metadata") or {},
                "created_at": "2026-08-27T00:00:00+00:00",
                "updated_at": "2026-08-27T00:00:00+00:00",
                "user_id": body.get("user_id"),
                "agent_id": body.get("agent_id"),
            }
            MEMORIES[new["id"]] = new
            self._json({"results": [new]})
        elif self.path == "/search":
            body = self._body()
            filters = body.get("filters") or {}
            if not any(filters.get(k) for k in ("user_id", "agent_id", "run_id")):
                self._json(
                    {"detail": "filters must contain at least one of: user_id, agent_id, run_id."},
                    400,
                )
                return
            hits = [
                m
                for m in MEMORIES.values()
                if m.get("user_id") == filters.get("user_id")
                and body["query"].lower() in m["memory"].lower()
            ]
            self._json({"results": hits[: body.get("top_k", 50)]})
        else:
            self._json({"detail": "not found"}, 404)

    def do_PUT(self):
        if not self._check_auth():
            return
        mem_id = self.path.rstrip("/").rsplit("/", 1)[1]
        body = self._body()
        assert "text" in body, "OpenMemory updates use the 'text' field, not 'memory'"
        MEMORIES[mem_id]["memory"] = body["text"]
        MEMORIES[mem_id]["metadata"] = body.get("metadata") or {}
        # OpenMemory only acknowledges; the record must be read back via GET.
        self._json({"message": "Memory updated successfully!"})

    def do_DELETE(self):
        if not self._check_auth():
            return
        mem_id = self.path.rstrip("/").rsplit("/", 1)[1]
        MEMORIES.pop(mem_id, None)
        self._json({"message": "Memory deleted successfully"})


@pytest.fixture
def om():
    reset_store()
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockOpenMemory)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    from memdeck.backends.openmemory import OpenMemoryBackend

    yield OpenMemoryBackend(
        Mem0Settings(
            host=f"http://127.0.0.1:{server.server_address[1]}", api_key=API_KEY
        )
    )
    server.shutdown()
    server.server_close()


# ---- read paths ----


def test_capabilities(om):
    caps = om.capabilities()
    assert caps.semantic_search and caps.create and caps.update and caps.delete
    assert not caps.server_side_filters


def test_list_slices_locally_and_reports_full_total(om):
    page = om.list_memories(page=2, page_size=2)
    assert [r.id for r in page.items] == ["m3"]
    assert page.total == 3  # total is the full-list length, not the page's


def test_list_scopes_by_user_id(om):
    page = om.list_memories(page=1, page_size=50, user_id="u1")
    assert [r.id for r in page.items] == ["m1", "m2"]


def test_list_parses_offset_timestamps(om):
    page = om.list_memories()
    m1 = next(r for r in page.items if r.id == "m1")
    assert m1.created_at.utcoffset().total_seconds() == 0


def test_get_returns_single_object(om):
    rec = om.get_memory("m1")
    assert rec.content == "likes tea" and rec.hash == "h1"


def test_get_not_found(om):
    with pytest.raises(NotFoundError):
        om.get_memory("missing")


def test_delete_removes(om):
    om.delete_memory("m1")
    with pytest.raises(NotFoundError):
        om.get_memory("m1")


def test_bad_key_raises_auth_error(om):
    om.settings.api_key = "wrong"
    with pytest.raises(AuthError):
        om.list_memories()


def test_unreachable_raises_backend_error():
    from memdeck.backends.openmemory import OpenMemoryBackend

    be = OpenMemoryBackend(Mem0Settings(host="http://127.0.0.1:1", api_key="k"))
    with pytest.raises(BackendError):
        be.list_memories()


# ---- write paths & search ----


def test_create_roundtrip(om):
    created = om.create_memory(
        content="new fact", user_id="u1", agent_id="a1", metadata={"k": "v"}
    )
    assert [r.id for r in created] == ["m9"]
    assert created[0].content == "new fact" and created[0].metadata == {"k": "v"}


def test_create_without_identifier_maps_400(om):
    with pytest.raises(BackendError) as ei:
        om.create_memory(content="orphan")
    assert "identifier" in (ei.value.detail or "")


def test_update_uses_text_and_reads_back(om):
    # The mock's PUT only acknowledges; a correct result proves the adapter
    # issued the follow-up GET, and the mock asserts the body used 'text'.
    rec = om.update_memory("m1", content="likes coffee", metadata={"category": "drink"})
    assert rec.content == "likes coffee"
    assert rec.metadata == {"category": "drink"}


def test_search_posts_filters_and_top_k(om):
    hits = om.search_memories(query="tea", user_id="u1", limit=5)
    assert [r.id for r in hits] == ["m1"]


def test_search_scopes_by_user(om):
    hits = om.search_memories(query="user", user_id="u2")
    assert [r.id for r in hits] == ["m3"]


def test_search_without_identifier_maps_400(om):
    with pytest.raises(BackendError) as ei:
        om.search_memories(query="anything")
    assert "filters" in (ei.value.detail or "")


# ---- registration ----


def test_registered_and_buildable():
    from memdeck.backends import REGISTRY, build_backend
    from memdeck.backends.openmemory import OpenMemoryBackend
    from memdeck.config import Config

    assert REGISTRY["openmemory"] is OpenMemoryBackend
    be = build_backend(
        Config(backend="openmemory", mem0=Mem0Settings(host="http://x", api_key="k"))
    )
    assert isinstance(be, OpenMemoryBackend) and be.settings.host == "http://x"
