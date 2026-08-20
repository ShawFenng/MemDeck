from __future__ import annotations

from datetime import datetime, time

from memdeck.backends.base import (
    MemoryBackend,
    MemoryFilters,
    MemoryRecord,
    Page,
    UnsupportedSearchError,
)


def record_to_json(record: MemoryRecord) -> dict:
    return {
        "id": record.id,
        "content": record.content,
        "metadata": record.metadata,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
        "user_id": record.user_id,
        "agent_id": record.agent_id,
        "hash": record.hash,
    }


FETCH_PAGE_SIZE = 100
MAX_FETCH_PAGES = 50


def _matches_filters(record: MemoryRecord, filters: MemoryFilters, local_tz) -> bool:
    if (
        filters.category is not None
        and record.metadata.get(filters.category_key) != filters.category
    ):
        return False
    if filters.date_from or filters.date_to:
        if record.created_at is None:
            return False
        if filters.date_from:
            start = datetime.combine(filters.date_from, time(0, 0, 0), tzinfo=local_tz)
            if record.created_at < start:
                return False
        if filters.date_to:
            end = datetime.combine(filters.date_to, time(23, 59, 59), tzinfo=local_tz)
            if record.created_at > end:
                return False
    return True


class QueryEngine:
    def __init__(self, backend: MemoryBackend) -> None:
        self.backend = backend

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        user_id: str | None = None,
        filters: MemoryFilters | None = None,
    ) -> Page:
        f = filters or MemoryFilters()
        if not f.active():
            return self.backend.list_memories(page=page, page_size=page_size, user_id=user_id)
        if self.backend.capabilities().server_side_filters:
            return self.backend.list_memories(
                page=page, page_size=page_size, user_id=user_id, filters=f
            )
        records = self._fetch_all(user_id)
        local_tz = datetime.now().astimezone().tzinfo
        filtered = [r for r in records if _matches_filters(r, f, local_tz)]
        total = len(filtered)
        start = (page - 1) * page_size
        return Page(items=filtered[start : start + page_size], total=total)

    def _fetch_all(self, user_id: str | None) -> list[MemoryRecord]:
        out: list[MemoryRecord] = []
        for p in range(1, MAX_FETCH_PAGES + 1):
            page = self.backend.list_memories(page=p, page_size=FETCH_PAGE_SIZE, user_id=user_id)
            out.extend(page.items)
            if len(page.items) < FETCH_PAGE_SIZE:
                break
        return out

    def get(self, mem_id: str) -> MemoryRecord:
        return self.backend.get_memory(mem_id)

    def create(
        self,
        *,
        content: str,
        user_id: str | None = None,
        agent_id: str | None = None,
        metadata: dict | None = None,
    ) -> list[MemoryRecord]:
        return self.backend.create_memory(
            content=content, user_id=user_id, agent_id=agent_id, metadata=metadata
        )

    def update(self, mem_id: str, *, content: str, metadata: dict) -> MemoryRecord:
        return self.backend.update_memory(mem_id, content=content, metadata=metadata)

    def delete(self, mem_id: str) -> None:
        self.backend.delete_memory(mem_id)

    def search(
        self, *, query: str, user_id: str | None = None, limit: int = 50
    ) -> list[MemoryRecord]:
        if not self.backend.capabilities().semantic_search:
            raise UnsupportedSearchError("backend does not support search")
        return self.backend.search_memories(query=query, user_id=user_id, limit=limit)
