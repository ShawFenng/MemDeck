from __future__ import annotations

from memdeck.backends import _mem0wire as wire
from memdeck.backends.base import (
    BackendCapabilities,
    MemoryBackend,
    MemoryFilters,
    MemoryRecord,
    NotFoundError,
    Page,
)
from memdeck.config import Mem0Settings

# OpenMemory has no pagination: /memories accepts only top_k, which the
# server caps at ALL_MEMORIES_LIMIT = 1000. We fetch the cap and slice here.
FETCH_LIMIT = 1000


class OpenMemoryBackend(MemoryBackend):
    """Self-hosted OpenMemory REST API (the docker "mem0/server" stack).

    Same memory-document model as the hosted /v1 dialect; differs in:
    X-API-Key auth, no /v1 prefix, no server-side pagination, POST /search
    with mandatory identifier filters, and a PUT that only acknowledges
    (so updates read the record back).
    """

    name = "openmemory"

    def __init__(self, settings: Mem0Settings) -> None:
        self.settings = settings

    def capabilities(self) -> BackendCapabilities:
        return BackendCapabilities(
            server_side_filters=False,
            semantic_search=True,
            create=True,
            update=True,
            delete=True,
        )

    def _api(self, method: str, path: str, body=None, params=None) -> dict:
        return wire.http_json(
            method,
            self.settings.host.rstrip("/") + path,
            headers={"X-API-Key": self.settings.api_key},
            body=body,
            params=params,
            name="openmemory",
        )

    # -- MemoryBackend ---------------------------------------------------

    def list_memories(
        self, *, page=1, page_size=50, user_id=None, filters: MemoryFilters | None = None
    ) -> Page:
        payload = self._api("GET", "/memories", params={"top_k": FETCH_LIMIT, "user_id": user_id})
        items = [wire.to_record(m) for m in payload.get("results", [])]
        start = (max(1, page) - 1) * page_size
        return Page(items=items[start : start + page_size], total=len(items))

    def get_memory(self, mem_id: str) -> MemoryRecord:
        payload = self._api("GET", f"/memories/{mem_id}")
        if not payload:
            # OpenMemory answers missing ids with 200 + null, not 404.
            raise NotFoundError(f"memory not found: {mem_id}")
        return wire.to_record(payload)

    def create_memory(
        self, *, content, user_id=None, agent_id=None, metadata=None
    ) -> list[MemoryRecord]:
        body: dict = {"messages": [{"role": "user", "content": content}]}
        if user_id:
            body["user_id"] = user_id
        if agent_id:
            body["agent_id"] = agent_id
        if metadata:
            body["metadata"] = metadata
        payload = self._api("POST", "/memories", body=body)
        return [wire.to_record(m) for m in payload.get("results", [])]

    def update_memory(self, mem_id: str, *, content: str, metadata: dict) -> MemoryRecord:
        self._api("PUT", f"/memories/{mem_id}", body={"text": content, "metadata": metadata})
        return self.get_memory(mem_id)

    def delete_memory(self, mem_id: str) -> None:
        self._api("DELETE", f"/memories/{mem_id}")

    def search_memories(self, *, query: str, user_id=None, limit=50) -> list[MemoryRecord]:
        filters: dict = {}
        if user_id:
            filters["user_id"] = user_id
        payload = self._api(
            "POST", "/search", body={"query": query, "top_k": limit, "filters": filters}
        )
        return [wire.to_record(m) for m in payload.get("results", [])]
