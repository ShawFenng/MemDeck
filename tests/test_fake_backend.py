from datetime import datetime, timezone

from memdeck.backends.base import BackendCapabilities, MemoryRecord, NotFoundError

from fake_backend import FakeBackend


def make_records():
    return [
        MemoryRecord(id="1", content="alpha", metadata={"category": "a"},
                     created_at=datetime(2026, 8, 18, 10, 0, tzinfo=timezone.utc)),
        MemoryRecord(id="2", content="beta", metadata={"category": "b"},
                     created_at=datetime(2026, 8, 19, 10, 0, tzinfo=timezone.utc)),
    ]


def test_list_and_pagination():
    be = FakeBackend(make_records())
    page = be.list_memories(page=1, page_size=1)
    assert [r.id for r in page.items] == ["1"]
    assert page.total == 2


def test_get_create_update_delete_roundtrip():
    be = FakeBackend(make_records())
    assert be.get_memory("1").content == "alpha"
    created = be.create_memory(content="gamma", user_id="u")
    assert len(created) == 1 and created[0].content == "gamma"
    gid = created[0].id
    updated = be.update_memory(gid, content="gamma2", metadata={"category": "c"})
    assert updated.content == "gamma2"
    be.delete_memory(gid)
    try:
        be.get_memory(gid)
        raise AssertionError("expected NotFoundError")
    except NotFoundError:
        pass


def test_search_substring():
    be = FakeBackend(make_records(), caps=BackendCapabilities(semantic_search=True, create=True,
                                                              update=True, delete=True))
    hits = be.search_memories(query="alph")
    assert [r.id for r in hits] == ["1"]
