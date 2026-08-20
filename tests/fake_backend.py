from __future__ import annotations

from datetime import datetime, time, timezone

from memdeck.backends.base import (
    BackendCapabilities,
    MemoryBackend,
    MemoryFilters,
    MemoryRecord,
    NotFoundError,
    Page,
)

LOCAL_TZ = datetime.now().astimezone().tzinfo

DEFAULT_CAPS = BackendCapabilities(
    server_side_filters=False,
    semantic_search=True,
    create=True,
    update=True,
    delete=True,
)


def _matches(record: MemoryRecord, filters: MemoryFilters) -> bool:
    if (
        filters.category is not None
        and record.metadata.get(filters.category_key) != filters.category
    ):
        return False
    if filters.date_from is not None or filters.date_to is not None:
        if record.created_at is None:
            return False
        if filters.date_from is not None:
            start = datetime.combine(filters.date_from, time(0, 0, 0), tzinfo=LOCAL_TZ)
            if record.created_at < start:
                return False
        if filters.date_to is not None:
            end = datetime.combine(filters.date_to, time(23, 59, 59), tzinfo=LOCAL_TZ)
            if record.created_at > end:
                return False
    return True


class FakeBackend(MemoryBackend):
    """In-memory reference implementation of MemoryBackend."""

    name = "fake"

    def __init__(
        self,
        records: list[MemoryRecord] | None = None,
        caps: BackendCapabilities = DEFAULT_CAPS,
    ) -> None:
        self._records: dict[str, MemoryRecord] = {r.id: r for r in (records or [])}
        self._caps = caps
        self._next_id = len(self._records) + 1
        self.filters_seen: MemoryFilters | None = None

    def capabilities(self) -> BackendCapabilities:
        return self._caps

    def list_memories(self, *, page=1, page_size=50, user_id=None, filters=None) -> Page:
        items = [r for r in self._records.values() if user_id is None or r.user_id == user_id]
        if filters is not None and filters.active():
            self.filters_seen = filters
            items = [r for r in items if _matches(r, filters)]
        total = len(items)
        start = (page - 1) * page_size
        return Page(items=items[start : start + page_size], total=total)

    def get_memory(self, mem_id: str) -> MemoryRecord:
        if mem_id not in self._records:
            raise NotFoundError(f"memory not found: {mem_id}")
        return self._records[mem_id]

    def create_memory(
        self, *, content, user_id=None, agent_id=None, metadata=None
    ) -> list[MemoryRecord]:
        mem_id = str(self._next_id)
        self._next_id += 1
        now = datetime.now(timezone.utc)
        record = MemoryRecord(
            id=mem_id,
            content=content,
            metadata=metadata or {},
            created_at=now,
            updated_at=now,
            user_id=user_id,
            agent_id=agent_id,
        )
        self._records[mem_id] = record
        return [record]

    def update_memory(self, mem_id: str, *, content: str, metadata: dict) -> MemoryRecord:
        record = self.get_memory(mem_id)
        record.content = content
        record.metadata = metadata
        record.updated_at = datetime.now(timezone.utc)
        return record

    def delete_memory(self, mem_id: str) -> None:
        if mem_id not in self._records:
            raise NotFoundError(f"memory not found: {mem_id}")
        del self._records[mem_id]

    def search_memories(self, *, query: str, user_id=None, limit=50) -> list[MemoryRecord]:
        q = query.lower()
        return [
            r
            for r in self._records.values()
            if q in r.content.lower() and (user_id is None or r.user_id == user_id)
        ][:limit]
