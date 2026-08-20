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
