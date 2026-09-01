# Writing a MemDeck backend

A backend is a class implementing `memdeck.backends.base.MemoryBackend` plus one
registry entry. The in-memory reference implementation is
[`tests/fake_backend.py`](../tests/fake_backend.py) — start there.

## Built-in backends

- **`mem0`** — the hosted API: `/v1/memories/` paths, `Authorization: Bearer`,
  server-side pagination.
- **`openmemory`** — self-hosted [OpenMemory](https://github.com/mem0ai/mem0)
  (the docker stack): `X-API-Key` auth, no `/v1` prefix, no server-side
  pagination (the server caps listing at 1000 memories; MemDeck paginates
  locally), `POST /search` requiring a `user_id`/`agent_id` filter, and
  updates that read the record back after the acknowledged PUT.
- **`openmemory-pg`** — the same self-hosted stack reached through its
  PostgreSQL vector store instead of the REST API. Reads (list/get/search)
  are plain SQL with true pagination, so there is no 1000-memory ceiling and
  the full history stays reachable. Writes still go through the REST API:
  direct-DB writes cannot produce the embedding vector or keep mem0's hash
  bookkeeping consistent. Semantic search embeds the query via a local
  [ollama](https://ollama.com) instance (`nomic-embed-text` by default) and
  orders by pgvector cosine distance. Requires the optional driver:
  `pip install 'memdeck[pg]'`.

All three share one wire layer ([`_mem0wire.py`](../src/memdeck/backends/_mem0wire.py))
for timestamp parsing, document conversion and HTTP transport.

### Configuring `openmemory-pg`

`~/.memdeck/config.json` (or the first-run wizard):

```json
{
  "backend": "openmemory-pg",
  "mem0": {
    "host": "http://localhost:8888",
    "api_key": "<openmemory admin key>",
    "user_id": "your-user"
  },
  "pgvector": {
    "dsn": "postgresql://postgres:<password>@localhost:8432/postgres",
    "ollama_host": "http://localhost:11434",
    "embed_model": "nomic-embed-text"
  }
}
```

The memories live in the `postgres` database of the stack's pgvector
container; publish its port (e.g. `127.0.0.1:8432:5432` in the compose file)
so MemDeck can reach it from the host. Env overrides: `MEMDECK_PG_DSN`,
`MEMDECK_OLLAMA_HOST`. Live integration tests run when `MEMDECK_PG_DSN` is
set (see `tests/test_pgvector_backend.py`).

## Contract

- Return `MemoryRecord` objects. Timestamps must be tz-aware (`datetime` with
  `tzinfo`); parse your backend's wire format yourself (see
  `_parse_mem0_time` in `src/memdeck/backends/mem0.py` for the mem0 Z-suffix
  handling).
- Declare `capabilities()`. The query engine passes `MemoryFilters` to
  `list_memories` **only** when `server_side_filters` is true; otherwise it
  fetches pages and filters locally.
- Raise typed errors: `NotFoundError`, `AuthError`, `BackendError`. Never
  include credentials in error messages — they surface in the UI.

## Register

Add your class to `REGISTRY` in `src/memdeck/backends/__init__.py`:

```python
REGISTRY: dict[str, type[MemoryBackend]] = {
    "mem0": Mem0Backend,
    "mybackend": MyBackend,
}
```

If your backend needs constructor settings, follow the `build_backend` pattern
used for mem0 (a settings dataclass on `memdeck.config.Config`).

## Test

Point the adapter tests at a mock HTTP server (see
`tests/test_mem0_backend.py`) and exercise: pagination, time normalization,
error mapping, and each capability flag.
