from __future__ import annotations

from memdeck.backends import _mem0wire as wire
from memdeck.backends.base import (
    BackendCapabilities,
    MemoryBackend,
    MemoryFilters,
    MemoryRecord,
    Page,
)
from memdeck.config import Mem0Settings


class Mem0Backend(MemoryBackend):
    """Hosted mem0 API: /v1 paths, Bearer auth, server-side pagination."""

    name = "mem0"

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
            headers={"Authorization": f"Bearer {self.settings.api_key}"},
            body=body,
            params=params,
            name="mem0",
        )

    # -- MemoryBackend ---------------------------------------------------

    def list_memories(
        self, *, page=1, page_size=50, user_id=None, filters: MemoryFilters | None = None
    ) -> Page:
        payload = self._api(
            "GET",
            "/v1/memories/",
            params={"page": page, "page_size": page_size, "user_id": user_id},
        )
        items = [wire.to_record(m) for m in payload.get("results", [])]
        return Page(items=items, total=payload.get("total", len(items)))

    def get_memory(self, mem_id: str) -> MemoryRecord:
        return wire.to_record(self._api("GET", f"/v1/memories/{mem_id}"))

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
        payload = self._api("POST", "/v1/memories/", body=body)
        return [wire.to_record(m) for m in payload.get("results", [])]

    def update_memory(self, mem_id: str, *, content: str, metadata: dict) -> MemoryRecord:
        return wire.to_record(
            self._api(
                "PUT", f"/v1/memories/{mem_id}", body={"memory": content, "metadata": metadata}
            )
        )

    def delete_memory(self, mem_id: str) -> None:
        self._api("DELETE", f"/v1/memories/{mem_id}")

    def search_memories(self, *, query: str, user_id=None, limit=50) -> list[MemoryRecord]:
        payload = self._api(
            "GET",
            "/v1/memories/search/",
            params={"query": query, "page_size": limit, "user_id": user_id},
        )
        return [wire.to_record(m) for m in payload.get("results", [])]
