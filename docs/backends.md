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

Both share one wire layer ([`_mem0wire.py`](../src/memdeck/backends/_mem0wire.py))
for timestamp parsing, document conversion and HTTP transport.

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
