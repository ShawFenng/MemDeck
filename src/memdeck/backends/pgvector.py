"""Direct-PostgreSQL backend for a self-hosted OpenMemory stack.

Reads (list/get/search) bypass the OpenMemory REST API and query the
pgvector store directly, which removes the API's hard top_k ceiling and
gives true pagination over the full history. Writes (create/update/delete)
still go through the REST API: direct-DB writes cannot produce the
embedding vector or keep mem0's hash bookkeeping consistent, so the REST
path remains the only correct way to mutate memories.

The OpenMemory vector store is a single table `memories(id uuid,
vector vector(N), payload jsonb)` where payload holds the memory document
(`data` is the content). Field mapping mirrors the server's
`_serialize_memory` so records look identical to the REST backend's.
"""

from __future__ import annotations

from datetime import datetime, time, timezone
from typing import Any

from memdeck.backends import _mem0wire as wire
from memdeck.backends.base import (
    BackendCapabilities,
    BackendError,
    MemoryBackend,
    MemoryFilters,
    MemoryRecord,
    NotFoundError,
    Page,
)
from memdeck.backends.openmemory import OpenMemoryBackend
from memdeck.config import Mem0Settings, PgVectorSettings

# Keep in sync with _RESERVED_PAYLOAD_KEYS in OpenMemory's server main.py:
# these payload keys become MemoryRecord fields, everything else metadata.
RESERVED_PAYLOAD_KEYS = {
    "data",
    "user_id",
    "agent_id",
    "run_id",
    "hash",
    "created_at",
    "updated_at",
    "expiration_date",
}

LIST_SQL = """
SELECT id, payload, COUNT(*) OVER() AS total
FROM memories
{where}
ORDER BY (payload->>'created_at') DESC NULLS LAST, id DESC
LIMIT %s OFFSET %s
"""

NEAREST_SQL = """
SELECT id, payload
FROM memories
{where}
ORDER BY vector <=> %s::vector
LIMIT %s
"""


def row_to_record(row_id: Any, payload: dict) -> MemoryRecord:
    return MemoryRecord(
        id=str(row_id),
        content=payload.get("data") or "",
        metadata={k: v for k, v in payload.items() if k not in RESERVED_PAYLOAD_KEYS},
        created_at=wire.parse_mem0_time(payload.get("created_at")),
        updated_at=wire.parse_mem0_time(payload.get("updated_at")),
        user_id=payload.get("user_id"),
        agent_id=payload.get("agent_id"),
        hash=payload.get("hash"),
    )


def filter_clauses(
    filters: MemoryFilters | None, user_id: str | None, local_tz=None
) -> tuple[list[str], list[Any]]:
    """Build WHERE clauses + params for list/search pushdown.

    Date bounds are interpreted as local days (matching the QueryEngine's
    local-filter semantics) and converted to UTC ISO strings; payload
    timestamps are stored as ISO text, so the comparison is lexical.
    """
    clauses: list[str] = []
    params: list[Any] = []
    if user_id:
        clauses.append("payload->>'user_id' = %s")
        params.append(user_id)
    if filters:
        if filters.category:
            clauses.append("payload->>%s = %s")
            params.extend([filters.category_key, filters.category])
        tz = local_tz or datetime.now().astimezone().tzinfo or timezone.utc
        if filters.date_from:
            start = (
                datetime.combine(filters.date_from, time.min, tzinfo=tz)
                .astimezone(timezone.utc)
                .isoformat()
            )
            clauses.append("payload->>'created_at' >= %s")
            params.append(start)
        if filters.date_to:
            end = (
                datetime.combine(filters.date_to, time.max, tzinfo=tz)
                .astimezone(timezone.utc)
                .isoformat()
            )
            clauses.append("payload->>'created_at' <= %s")
            params.append(end)
    return clauses, params


class PgVectorBackend(MemoryBackend):
    """Self-hosted OpenMemory reached via its PostgreSQL vector store.

    Requires the optional `psycopg` dependency (`pip install memdeck[pg]`).
    """

    name = "openmemory-pg"

    def __init__(self, settings: PgVectorSettings, mem0: Mem0Settings) -> None:
        if not settings.dsn:
            raise BackendError("openmemory-pg requires a PostgreSQL DSN")
        self.settings = settings
        self._rest = OpenMemoryBackend(mem0)

    def capabilities(self) -> BackendCapabilities:
        return BackendCapabilities(
            server_side_filters=True,
            semantic_search=True,
            create=True,
            update=True,
            delete=True,
        )

    def _connect(self):
        try:
            import psycopg
        except ImportError as e:
            raise BackendError(
                "openmemory-pg needs the optional psycopg driver; "
                "install with: pip install 'memdeck[pg]'"
            ) from e
        try:
            return psycopg.connect(self.settings.dsn)
        except Exception as e:  # psycopg raises its own exception hierarchy
            raise BackendError(f"cannot connect to PostgreSQL: {e}") from e

    def _exec(self, sql: str, params: list[Any]) -> list[tuple]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    # -- MemoryBackend ---------------------------------------------------

    def list_memories(
        self, *, page=1, page_size=50, user_id=None, filters: MemoryFilters | None = None
    ) -> Page:
        clauses, params = filter_clauses(filters, user_id)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        offset = (max(1, page) - 1) * page_size
        rows = self._exec(LIST_SQL.format(where=where), [*params, page_size, offset])
        items = [row_to_record(r[0], r[1]) for r in rows]
        total = rows[0][2] if rows else 0
        return Page(items=items, total=int(total))

    def get_memory(self, mem_id: str) -> MemoryRecord:
        rows = self._exec("SELECT id, payload FROM memories WHERE id = %s", [mem_id])
        if not rows:
            raise NotFoundError(f"memory not found: {mem_id}")
        return row_to_record(rows[0][0], rows[0][1])

    def create_memory(
        self, *, content, user_id=None, agent_id=None, metadata=None
    ) -> list[MemoryRecord]:
        return self._rest.create_memory(
            content=content, user_id=user_id, agent_id=agent_id, metadata=metadata
        )

    def update_memory(self, mem_id: str, *, content: str, metadata: dict) -> MemoryRecord:
        return self._rest.update_memory(mem_id, content=content, metadata=metadata)

    def delete_memory(self, mem_id: str) -> None:
        self._rest.delete_memory(mem_id)

    def search_memories(self, *, query: str, user_id=None, limit=50) -> list[MemoryRecord]:
        embedding = self._embed(query)
        clauses, params = filter_clauses(None, user_id)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        vector_literal = "[" + ",".join(repr(float(v)) for v in embedding) + "]"
        rows = self._exec(NEAREST_SQL.format(where=where), [*params, vector_literal, limit])
        return [row_to_record(r[0], r[1]) for r in rows]

    def _embed(self, text: str) -> list[float]:
        payload = wire.http_json(
            "POST",
            self.settings.ollama_host.rstrip("/") + "/api/embeddings",
            body={"model": self.settings.embed_model, "prompt": text},
            name="ollama",
        )
        embedding = payload.get("embedding")
        if not embedding:
            raise BackendError(
                f"ollama returned no embedding for model {self.settings.embed_model!r}",
                detail=str(payload)[:200],
            )
        return embedding
