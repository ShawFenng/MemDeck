from datetime import date, datetime, timezone

from memdeck.backends.base import MemoryFilters, MemoryRecord
from memdeck.core import record_to_json


def test_record_to_json_roundtrip():
    r = MemoryRecord(
        id="abc",
        content="likes tea",
        metadata={"category": "preference"},
        created_at=datetime(2026, 8, 19, 6, 51, 16, tzinfo=timezone.utc),
        user_id="u1",
    )
    j = record_to_json(r)
    assert j["id"] == "abc"
    assert j["content"] == "likes tea"
    assert j["created_at"] == "2026-08-19T06:51:16+00:00"
    assert j["updated_at"] is None
    assert j["metadata"] == {"category": "preference"}
    assert j["user_id"] == "u1" and j["agent_id"] is None and j["hash"] is None


def test_filters_active():
    assert not MemoryFilters().active()
    assert MemoryFilters(category="x").active()
    assert MemoryFilters(date_from=date(2026, 8, 19)).active()
    assert not MemoryFilters(category_key="category").active()


from datetime import date, datetime, time, timedelta, timezone

from memdeck.backends.base import BackendCapabilities, MemoryFilters, MemoryRecord, UnsupportedSearchError
from memdeck.core import QueryEngine

from fake_backend import FakeBackend

LOCAL_TZ = datetime.now().astimezone().tzinfo


def record(id_, category, day, hour=10):
    return MemoryRecord(
        id=id_, content=f"m{id_}", metadata={"category": category},
        created_at=datetime(2026, 8, day, hour, tzinfo=timezone.utc),
    )


def populated(n_extra=0):
    records = [
        record("1", "a", 18), record("2", "a", 19), record("3", "b", 19),
    ] + [record(f"x{i}", "bulk", 17) for i in range(n_extra)]
    return FakeBackend(records)


def test_no_filters_passthrough():
    be = populated()
    page = QueryEngine(be).list(page=1, page_size=2)
    assert page.total == 3
    assert [r.id for r in page.items] == ["1", "2"]


def test_local_category_filter_has_correct_total():
    be = populated()  # server_side_filters=False -> local path
    page = QueryEngine(be).list(page=1, page_size=50, filters=MemoryFilters(category="a"))
    assert page.total == 2
    assert be.filters_seen is None  # engine must NOT push filters to this backend


def test_local_date_filter_local_tz_boundaries():
    be = populated()
    # "today" in local tz converted to UTC may span the 18th/19th; assert via engine boundary math
    f = MemoryFilters(date_from=date(2026, 8, 19), date_to=date(2026, 8, 19))
    page = QueryEngine(be).list(filters=f)
    start = datetime.combine(date(2026, 8, 19), time(0, 0, 0), tzinfo=LOCAL_TZ)
    end = datetime.combine(date(2026, 8, 19), time(23, 59, 59), tzinfo=LOCAL_TZ)
    for r in page.items:
        assert start <= r.created_at <= end


def test_records_without_created_at_dropped_only_under_date_filter():
    be = FakeBackend([
        record("1", "a", 18),
        MemoryRecord(id="2", content="no-time", metadata={"category": "a"}),
    ])
    all_ = QueryEngine(be).list(filters=MemoryFilters(category="a"))
    assert [r.id for r in all_.items] == ["1", "2"]  # category filter keeps it
    dated = QueryEngine(be).list(filters=MemoryFilters(date_from=date(2026, 8, 18)))
    assert [r.id for r in dated.items] == ["1"]  # date filter drops it


def test_server_side_filters_passthrough():
    caps = BackendCapabilities(server_side_filters=True, semantic_search=True,
                               create=True, update=True, delete=True)
    be = populated()
    be._caps = caps
    engine = QueryEngine(be)
    engine.list(filters=MemoryFilters(category="a"))
    assert be.filters_seen is not None and be.filters_seen.category == "a"


def test_fetch_all_pages_until_short_page():
    be = populated(n_extra=150)  # 153 records -> pages of 100 + 53
    page = QueryEngine(be).list(page=2, page_size=50, filters=MemoryFilters(category="bulk"))
    assert page.total == 150
    assert len(page.items) == 50
    assert page.items[0].id == "x50"  # second page of bulk records


def test_local_pagination_slice():
    be = populated(n_extra=150)
    page = QueryEngine(be).list(page=2, page_size=2, filters=MemoryFilters(category="bulk"))
    assert page.total == 150 and len(page.items) == 2
    assert page.items[0].id == "x2"


def test_search_capability_gate():
    be = populated()
    be._caps = BackendCapabilities()  # no semantic search
    try:
        QueryEngine(be).search(query="a")
        raise AssertionError("expected UnsupportedSearchError")
    except UnsupportedSearchError:
        pass
