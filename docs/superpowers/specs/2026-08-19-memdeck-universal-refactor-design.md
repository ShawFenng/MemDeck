# MemDeck v1 — Universal Memory Manager Refactor

> English (canonical) | [简体中文](2026-08-19-memdeck-universal-refactor-design.zh-CN.md)

Date: 2026-08-19
Status: Approved design, pre-implementation

## Summary

Transform MemDeck from a single-purpose mem0 browsing tool (one 1350-line script,
Chinese-only UI, hermes-specific conventions) into a general-purpose agent memory
manager with a capability-driven backend abstraction, an English UI, hardened local
security, and standard open-source packaging. Scope of v1: one real backend (mem0)
plus a tested abstraction layer that the next backend can plug into.

## Goals

1. **Backend abstraction** — `MemoryBackend` ABC + capability negotiation; mem0
   adapter migrates all existing REST/timezone logic unchanged in behavior.
2. **De-hermes-ification** — no hardcoded strategy names, colors, or config paths.
   Categories are discovered dynamically from data.
3. **English UI** — full re-text; locale-aware timestamps.
4. **Security hardening** — local service protection (DNS rebinding, CSRF, XSS)
   and secret management (env vars, first-run web wizard, no plaintext echo).
5. **Open-source scaffolding** — standard Python package, tests, CI, docs.

## Non-Goals (v1)

- Backends other than mem0 (abstraction must make the *next* one cheap, not ship it).
- Visual redesign, dark mode (keep current liquid-glass look, re-texted).
- Content redaction / masking of memory previews.
- i18n framework (English only), frontend JS test framework (no-build frontend kept).
- Plugin entry-point discovery for backends (explicit registry dict is enough).
- Multi-user auth on the local server (single-user localhost tool).

## 1. Project Structure

```
MemDeck/
├── pyproject.toml              # hatchling; zero runtime deps; memdeck console script
├── README.md                   # English rewrite
├── README.zh-CN.md             # Chinese translation (community-maintained)
├── LICENSE / .gitignore        # unchanged (MIT)
├── .github/workflows/ci.yml    # py 3.10–3.13: ruff + pytest
├── docs/backends.md            # contributor guide: writing a backend
├── src/memdeck/
│   ├── __init__.py
│   ├── __main__.py             # python -m memdeck
│   ├── cli.py                  # flags: --port --host --config --no-browser --setup --version
│   ├── config.py               # load + env overrides + atomic save (wizard target)
│   ├── server.py               # ThreadingHTTPServer, routing, security middleware
│   ├── core.py                 # MemoryRecord, MemoryFilters, QueryEngine
│   ├── backends/
│   │   ├── __init__.py         # REGISTRY = {"mem0": Mem0Backend}
│   │   ├── base.py             # ABC + BackendCapabilities + Page
│   │   └── mem0.py             # mem0 REST adapter (current logic moves here)
│   └── web/                    # served via importlib.resources, no build step
│       ├── index.html
│       ├── app.js
│       └── style.css
└── tests/
    ├── conftest.py             # fake backend fixture, mock mem0 server fixture
    ├── fake_backend.py         # in-memory ABC implementation (reference impl)
    ├── test_config.py
    ├── test_core.py
    ├── test_server.py
    └── test_mem0_backend.py
```

Runtime dependencies: **none** (stdlib only). Dev dependencies: `pytest`, `ruff`.
Python `>=3.10`. No real config file is ever committed; only the loader, wizard,
and docs live in the repo.

## 2. Backend Abstraction (`backends/base.py`)

```python
@dataclass(frozen=True)
class BackendCapabilities:
    server_side_filters: bool    # backend can apply MemoryFilters natively
    semantic_search: bool
    create: bool
    update: bool
    delete: bool

@dataclass
class MemoryRecord:              # canonical shape; the frontend sees only this
    id: str
    content: str                 # from mem0's `memory` field
    metadata: dict
    created_at: datetime | None  # REQUIRED tz-aware if set; adapters normalize
    updated_at: datetime | None
    user_id: str | None
    agent_id: str | None
    hash: str | None

@dataclass
class MemoryFilters:
    category: str | None = None          # equality on metadata[category_key]
    category_key: str = "category"
    date_from: date | None = None        # inclusive, interpreted in local tz
    date_to: date | None = None          # inclusive, through 23:59:59 local

@dataclass
class Page:
    items: list[MemoryRecord]
    total: int                    # total matching records (best known)

class MemoryBackend(ABC):
    name: ClassVar[str]

    def capabilities(self) -> BackendCapabilities: ...
    def list_memories(self, *, page: int, page_size: int,
                      user_id: str | None = None,
                      filters: MemoryFilters | None = None) -> Page: ...
    def get_memory(self, mem_id: str) -> MemoryRecord: ...
    def create_memory(self, *, content: str, user_id: str | None,
                      agent_id: str | None,
                      metadata: dict | None = None) -> list[MemoryRecord]: ...
    def update_memory(self, mem_id: str, *, content: str,
                      metadata: dict) -> MemoryRecord: ...
    def delete_memory(self, mem_id: str) -> None: ...
    def search_memories(self, *, query: str, user_id: str | None,
                        limit: int = 50) -> list[MemoryRecord]: ...
```

Contract details:

- **Filters are passed only when `capabilities().server_side_filters` is true.**
  The query engine (core.py) decides; adapters never see filters otherwise.
- **Time normalization belongs to adapters.** The mem0 adapter owns the current
  `_parse_mem0_time` logic (Z-suffix, naive-assumed-UTC). Core compares only
  tz-aware datetimes.
- **Errors**: adapters raise typed exceptions (`BackendError`, `NotFoundError`,
  `AuthError`) mapped by the server layer to HTTP statuses; they must never
  include the API key in messages.
- Registry is an explicit dict; adding a backend = one class + one dict entry.

## 3. Capability-Driven Query Engine (`core.py`)

Single code path for listing, used by `GET /api/memories`:

- **No filters** → passthrough: `backend.list_memories(page, page_size, user_id)`.
- **Filters active + `server_side_filters`** → pass filters through, trust
  backend pagination/total.
- **Filters active + not supported** (mem0 today) → bounded fetch-all loop
  (page_size 100, hard cap 50 pages / 5000 records), then local filter, then
  local pagination with correct `total`. This unifies the current date-filter
  path and fixes the existing bug where category filtering kept the unfiltered
  `total`, producing wrong page counts.

Local date filtering semantics (preserved from current tool): `date_from` starts
00:00:00 local, `date_to` ends 23:59:59 local, compared against tz-aware record
timestamps.

Search: if `capabilities().semantic_search` is false, `/api/search` returns
`501 {"error": "backend does not support search"}` and the frontend disables the
search box with an explanatory tooltip. No fake local "search" fallback.

## 4. Configuration & First-Run Wizard

Config lives at `~/.memdeck/config.json` (override: `--config PATH`), created by
the wizard, never by the repo:

```json
{
  "backend": "mem0",
  "mem0": {
    "host": "https://…",
    "api_key": "…",
    "user_id": "…",
    "agent_id": "…"
  },
  "ui": { "category_key": "category" }
}
```

Environment overrides take precedence over the file:
`MEMDECK_BACKEND`, `MEMDECK_MEM0_HOST`, `MEMDECK_MEM0_API_KEY`,
`MEMDECK_MEM0_USER_ID`, `MEMDECK_MEM0_AGENT_ID`, `MEMDECK_CATEGORY_KEY`.
A complete env-var setup is valid without any file.

**Wizard flow** (replaces any CLI `init`):

1. `memdeck` starts even with no config; browser opens as usual.
2. `GET /api/setup/status` → `{needed: true, backends: ["mem0"], prefilled: {host,
   user_id, agent_id, category_key}}`. Frontend renders the setup page (English,
   same visual language): backend dropdown (single option today, dynamic),
   host, API key, optional user_id / agent_id / category_key.
3. `POST /api/setup/test` — server attempts `list_memories(page_size=1)` with the
   submitted values; returns ok/error detail. Nothing is written.
4. `POST /api/setup/complete` — same validation, then **atomic write**:
   tempfile in the same directory + `os.replace`, file created `0o600`. Config
   is hot-reloaded into the running server; UI proceeds to the main app without
   restart.
5. Reconfigure via `memdeck --setup` (forces wizard mode). Prefill carries all
   non-secret fields; the API key is **never** echoed back.

**Gating (security-critical):** setup endpoints accept secrets and therefore are
open **only** while unconfigured or under `--setup`. Once configured, they return
`403`. This prevents a config-overwrite backdoor that would neuter the CSRF
defenses.

Startup warns (does not block) if the config file mode is looser than `0600`.

Legacy data: users of the hermes-era tool set `"category_key": "__strategy__"`
to keep their existing strategy tags working. Nothing hermes-specific ships in
code.

## 5. Server & Security Hardening (`server.py`)

- `ThreadingHTTPServer` (fixes head-of-line blocking during slow searches).
- Default bind `127.0.0.1:8765`; `--host` override documented as risky.
- **No CORS headers at all** — same-origin app; wildcard `Allow-Origin` removed.
- **DNS-rebinding defense**: `Host` header must be one of
  `localhost:PORT`, `127.0.0.1:PORT`, `[::1]:PORT` (plus the literal bind host
  if non-default); otherwise `403`.
- **CSRF defense** on POST/PUT/DELETE: if `Origin` is present it must be
  same-origin; if `Sec-Fetch-Site` is present it must be `same-origin` or
  `none`; `Content-Type` must be `application/json`. Violations → `403`.
- **Secrets**: API key is read server-side only; every JSON response is asserted
  (in tests) to never contain it. `/api/config` exposes only `backend`,
  capabilities, `user_id`, `agent_id`, `host`.
- Static assets served from package resources with correct `Content-Type` and
  `Content-Length`; no directory traversal (fixed asset names only).

## 6. Frontend (`web/`)

- Files split (index.html / app.js / style.css); still vanilla, no build.
- **English UI** throughout; timestamps via `new Date(...).toLocaleString()`
  following browser locale.
- **Dynamic categories**: filter chips = "All" + distinct values of
  `metadata[category_key]` observed in loaded records. Color assignment: stable
  hash of the category name into an 8-color palette (card stripe + tag reuse
  it). The four hardcoded Chinese strategies and their palette are deleted.
- **XSS fix**: every dynamic interpolation goes through an `esc()` helper
  (including list-card previews); inline `onclick="fn('${id}')"` string
  interpolation is replaced by `data-id` attributes + event delegation.
- `/api/config` capabilities drive UI affordances: search box disabled when
  unsupported.
- Keep: liquid-glass visuals, debounced search (400 ms, ≥2 chars), date quick
  presets (Today / 7 days / 30 days / All), toasts, pagination, create/edit/
  delete flows.

## 7. API Surface (canonical)

| Route | Method | Notes |
|---|---|---|
| `/` , `/app.js`, `/style.css` | GET | static assets |
| `/api/config` | GET | backend name, capabilities, non-secret fields |
| `/api/setup/status` | GET | wizard gating + prefill (non-secret) |
| `/api/setup/test` | POST | connection test, no persistence |
| `/api/setup/complete` | POST | validate + atomic save (gated, §4) |
| `/api/memories` | GET | `page`, `page_size`, `category`, `date_from`, `date_to` |
| `/api/memories` | POST | body `{content, user_id?, agent_id?, metadata?}` |
| `/api/memories/{id}` | GET/PUT/DELETE | PUT body `{content, metadata}` |
| `/api/search` | GET | `q`; `501` when unsupported |

Responses serialize `MemoryRecord` (dates as ISO 8601 with offset). Error shape:
`{"error": {"message": str, "detail"?: str}}` with status mapping: backend
network/5xx → `502`; `NotFoundError` → `404`; `AuthError` → `502` with hint
(the wizard's test endpoint surfaces actionable detail); invalid JSON body →
`400`; unknown route → `404`; capability unsupported → `501`; security
violations → `403`.

## 8. Testing & CI

- `tests/fake_backend.py`: in-memory `MemoryBackend` (dict + optional search
  stub). Doubles as the contributor reference implementation cited by
  `docs/backends.md`.
- `test_core.py`: filter/pagination math (incl. correct `total` under local
  filtering), timezone boundary comparisons, capability branch selection.
- `test_mem0_backend.py`: mock mem0 HTTP server (stdlib, in-test) exercising
  adapter — pagination loop, time normalization (Z-suffix, naive, garbage),
  error mapping, auth header.
- `test_config.py`: load, env precedence, atomic save, `0600` mode, legacy
  `__strategy__` key pass-through.
- `test_server.py`: Host validation, Origin/`Sec-Fetch-Site`/Content-Type
  enforcement, setup gating (`403` when configured), key-absent-from-responses,
  canonical error statuses.
- Frontend correctness is covered by backend tests + manual verification
  (accepted trade-off: no JS test framework in the no-build frontend).
- CI (GitHub Actions): matrix Python 3.10/3.11/3.12/3.13; `ruff check`,
  `ruff format --check`, `pytest`.

## 9. Open-Source Scaffolding

- README: what/why, screenshot placeholder section, install (`pipx install .`
  and from PyPI later), quick start, configuration (file + env table), security
  notes (what is and is not protected), backend guide link, migration note for
  hermes-era users.
- `docs/backends.md`: ABC walkthrough + fake backend as example + registry how-to.
- `CONTRIBUTING.md`: brief (setup, test, PR expectations).
- LICENSE stays MIT.

## Acceptance Criteria

1. `pipx install .` → `memdeck` launches; first run shows the wizard; a valid
   mem0 server config lands in `~/.memdeck/config.json` (`0600`) and the main
   app is usable without restart.
2. With `category_key: "__strategy__"`, the user's existing hermes memories
   render with correct dynamic category chips.
3. All list/filter/date/search/create/edit/delete flows work against a real
   mem0 instance; page counts are correct under category filtering.
4. Malicious cross-origin pages cannot mutate data (Origin/Host/Content-Type
   checks verified by tests); list rendering escapes hostile content.
5. API key never appears in any response or log; env-var-only configuration
   works end to end.
6. CI green on Python 3.10–3.13; ruff clean.

## Migration (from the hermes-era tool)

1. Run `memdeck`; wizard replaces `~/.hermes/mem0.json` usage (old file is left
   untouched; MemDeck never reads it).
2. Set `category_key: "__strategy__"` in the wizard (or edit config) for legacy
   strategy tags.
3. Old `mem0_manager.py` is removed from the repo root in this refactor.
