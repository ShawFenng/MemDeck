# MemDeck v1 Universal Memory Manager — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild MemDeck as a standard Python package with a capability-driven backend abstraction (mem0 first), first-run web wizard, hardened local security, and an English UI — per the approved spec `docs/superpowers/specs/2026-08-19-memdeck-universal-refactor-design.md`.

**Architecture:** Stdlib-only package (`src/memdeck/`): `config.py` (file + env), `backends/base.py` (ABC + canonical `MemoryRecord`), `backends/mem0.py` (REST adapter owning time normalization), `core.py` (`QueryEngine` — passes filters through when the backend supports them, otherwise bounded fetch-all + local filter + local pagination), `server.py` (`ThreadingHTTPServer` + Host/Origin/Sec-Fetch-Site/Content-Type enforcement + gated setup endpoints + static assets), `web/` (vanilla JS frontend, English, dynamic categories).

**Tech Stack:** Python ≥3.10 stdlib only (zero runtime deps); hatchling build; pytest + ruff as dev deps; GitHub Actions CI.

## Global Constraints

- Python `>=3.10`; **zero runtime dependencies** (stdlib only); dev deps exactly `pytest`, `ruff`.
- All commands run from repo root `/Users/shawn/Documents/CodeBase.nosync/MemDeck`; the venv lives at `.venv` (create in Task 1; invoke as `.venv/bin/python`).
- UI text is English-only. No hermes-specific strings in code; `"__strategy__"` appears only as a documented legacy value users may set for `category_key`.
- The API key never appears in any HTTP response or log line (tests assert this).
- No real config file or secret is ever committed.
- Conventional commits (`feat:`, `test:`, `docs:`, `chore:`, `refactor:`).
- Canonical record field seen by the frontend is `content` (mem0's `memory` field is renamed by the adapter).
- `/api/memories` list envelope: `{"results": [...], "total": n, "page": p, "page_size": s}`. Error envelope: `{"error": {"message": str, "detail"?: str}}`.

---

### Task 1: Package scaffolding + CLI entry point

**Files:**
- Create: `pyproject.toml`
- Create: `src/memdeck/__init__.py`
- Create: `src/memdeck/__main__.py`
- Create: `src/memdeck/cli.py`
- Create: `tests/test_cli.py`

**Interfaces:**
- Produces: `memdeck.cli.main(argv: list[str] | None = None) -> int`; `memdeck.__version__ = "0.1.0"`; console script `memdeck`; venv at `.venv`.

- [ ] **Step 1: Create the venv and verify Python version**

```bash
python3 --version          # expect 3.10 or newer
python3 -m venv .venv
```

- [ ] **Step 2: Write `pyproject.toml`**

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "memdeck"
version = "0.1.0"
description = "Universal agent memory manager - browse, search, and edit memories across backends"
readme = "README.md"
license = { text = "MIT" }
requires-python = ">=3.10"
dependencies = []

[project.scripts]
memdeck = "memdeck.cli:main"

[project.optional-dependencies]
dev = ["pytest>=8", "ruff>=0.6"]

[tool.hatch.build.targets.wheel]
packages = ["src/memdeck"]

[tool.ruff]
line-length = 100
target-version = "py310"
src = ["src", "tests"]
```

- [ ] **Step 3: Create package modules**

`src/memdeck/__init__.py`:

```python
__version__ = "0.1.0"
```

`src/memdeck/__main__.py`:

```python
from memdeck.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
```

`src/memdeck/cli.py`:

```python
import argparse

import memdeck


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memdeck", description="Universal agent memory manager")
    parser.add_argument("--version", action="version", version=f"memdeck {memdeck.__version__}")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port (default 8765)")
    parser.add_argument("--config", default=None, help="Path to config file (default ~/.memdeck/config.json)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser")
    parser.add_argument("--setup", action="store_true", help="Force the first-run setup wizard")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from memdeck.server import run_server

    run_server(
        host=args.host,
        port=args.port,
        config_path=args.config,
        open_browser=not args.no_browser,
        force_setup=args.setup,
    )
    return 0
```

(`run_server` does not exist yet; the CLI is not invoked without flags until Task 10. If a linter complains about the deferred import, keep it — it avoids import cycles later.)

- [ ] **Step 4: Install editable + dev deps**

```bash
.venv/bin/pip install -e ".[dev]"
```

Expected: `Successfully installed memdeck-0.1.0 ...`

- [ ] **Step 5: Write the failing test** — `tests/test_cli.py`

```python
import subprocess
import sys


def test_version_flag():
    out = subprocess.run(
        [sys.executable, "-m", "memdeck", "--version"], capture_output=True, text=True
    )
    assert out.returncode == 0
    assert out.stdout.strip() == "memdeck 0.1.0"
```

- [ ] **Step 6: Run it and verify it passes**

```bash
.venv/bin/python -m pytest tests/test_cli.py -v
```

Expected: 1 passed.

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml src tests .gitignore
git commit -m "feat: package scaffolding with memdeck CLI entry point"
```

(Ensure `.venv/` is gitignored; append `.venv/` to `.gitignore` if absent.)

---

### Task 2: Configuration module (load, env overrides, atomic 0600 save)

**Files:**
- Create: `src/memdeck/config.py`
- Create: `tests/conftest.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:
  - `Mem0Settings(host: str = "", api_key: str = "", user_id: str = "", agent_id: str = "")`
  - `UISettings(category_key: str = "category")`
  - `Config(backend: str = "mem0", mem0: Mem0Settings, ui: UISettings)`
  - `default_path() -> Path` (`~/.memdeck/config.json`)
  - `load_config(path: Path | None = None) -> Config` (env vars override file)
  - `is_complete(cfg: Config) -> bool` (backend + host + api_key present)
  - `save_config(cfg: Config, path: Path | None = None) -> Path` (atomic, mode 0600)
  - `mode_too_open(path: Path) -> bool` (any group/other permission bit set)

- [ ] **Step 1: Create `tests/conftest.py`** (env hygiene for every later test)

```python
import os

import pytest


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("MEMDECK_"):
            monkeypatch.delenv(key, raising=False)
```

- [ ] **Step 2: Write the failing tests** — `tests/test_config.py`

```python
import json
import stat
from pathlib import Path

from memdeck.config import Config, Mem0Settings, is_complete, load_config, save_config


def test_missing_file_returns_defaults(tmp_path):
    cfg = load_config(tmp_path / "absent.json")
    assert cfg.backend == "mem0"
    assert cfg.mem0.host == "" and cfg.mem0.api_key == ""
    assert cfg.ui.category_key == "category"
    assert not is_complete(cfg)


def test_load_reads_file(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(
        json.dumps(
            {
                "backend": "mem0",
                "mem0": {"host": "https://file", "api_key": "file-key", "user_id": "u"},
                "ui": {"category_key": "__strategy__"},
            }
        )
    )
    cfg = load_config(p)
    assert cfg.mem0.host == "https://file"
    assert cfg.mem0.api_key == "file-key"
    assert cfg.mem0.user_id == "u"
    assert cfg.ui.category_key == "__strategy__"
    assert is_complete(cfg)


def test_env_overrides_file(tmp_path, monkeypatch):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"mem0": {"host": "https://file", "api_key": "file-key"}}))
    monkeypatch.setenv("MEMDECK_MEM0_API_KEY", "env-key")
    monkeypatch.setenv("MEMDECK_CATEGORY_KEY", "__strategy__")
    monkeypatch.setenv("MEMDECK_MEM0_USER_ID", "env-user")
    cfg = load_config(p)
    assert cfg.mem0.api_key == "env-key"
    assert cfg.mem0.host == "https://file"  # file value kept where env absent
    assert cfg.mem0.user_id == "env-user"
    assert cfg.ui.category_key == "__strategy__"


def test_empty_env_value_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("MEMDECK_MEM0_HOST", "")
    cfg = load_config(tmp_path / "absent.json")
    assert cfg.mem0.host == ""


def test_save_is_atomic_and_0600(tmp_path):
    p = tmp_path / "sub" / "config.json"
    out = save_config(Config(mem0=Mem0Settings(host="https://h", api_key="k")), p)
    data = json.loads(out.read_text())
    assert data == {
        "backend": "mem0",
        "mem0": {"host": "https://h", "api_key": "k", "user_id": "", "agent_id": ""},
        "ui": {"category_key": "category"},
    }
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert not list(out.parent.glob("*.tmp"))  # no temp leftovers


def test_is_complete_matrix():
    assert is_complete(Config(mem0=Mem0Settings(host="h", api_key="k")))
    assert not is_complete(Config(mem0=Mem0Settings(host="h", api_key="")))
    assert not is_complete(Config(mem0=Mem0Settings(host="", api_key="k")))


def test_mode_too_open(tmp_path):
    p = tmp_path / "open.json"
    p.write_text("{}")
    p.chmod(0o644)
    from memdeck.config import mode_too_open

    assert mode_too_open(p)
    p.chmod(0o600)
    assert not mode_too_open(p)
```

- [ ] **Step 3: Run tests to verify they fail**

```bash
.venv/bin/python -m pytest tests/test_config.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'memdeck.config'`.

- [ ] **Step 4: Implement `src/memdeck/config.py`**

```python
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Mem0Settings:
    host: str = ""
    api_key: str = ""
    user_id: str = ""
    agent_id: str = ""


@dataclass
class UISettings:
    category_key: str = "category"


@dataclass
class Config:
    backend: str = "mem0"
    mem0: Mem0Settings = field(default_factory=Mem0Settings)
    ui: UISettings = field(default_factory=UISettings)


def default_path() -> Path:
    return Path.home() / ".memdeck" / "config.json"


def load_config(path: Path | None = None) -> Config:
    p = path or default_path()
    cfg = Config()
    if p.exists():
        raw = json.loads(p.read_text())
        cfg.backend = raw.get("backend", cfg.backend)
        for key, value in raw.get("mem0", {}).items():
            if hasattr(cfg.mem0, key):
                setattr(cfg.mem0, key, value)
        for key, value in raw.get("ui", {}).items():
            if hasattr(cfg.ui, key):
                setattr(cfg.ui, key, value)
    env = os.environ.get
    if env("MEMDECK_BACKEND"):
        cfg.backend = env("MEMDECK_BACKEND")
    if env("MEMDECK_MEM0_HOST"):
        cfg.mem0.host = env("MEMDECK_MEM0_HOST")
    if env("MEMDECK_MEM0_API_KEY"):
        cfg.mem0.api_key = env("MEMDECK_MEM0_API_KEY")
    if env("MEMDECK_MEM0_USER_ID"):
        cfg.mem0.user_id = env("MEMDECK_MEM0_USER_ID")
    if env("MEMDECK_MEM0_AGENT_ID"):
        cfg.mem0.agent_id = env("MEMDECK_MEM0_AGENT_ID")
    if env("MEMDECK_CATEGORY_KEY"):
        cfg.ui.category_key = env("MEMDECK_CATEGORY_KEY")
    return cfg


def is_complete(cfg: Config) -> bool:
    return bool(cfg.backend and cfg.mem0.host and cfg.mem0.api_key)


def save_config(cfg: Config, path: Path | None = None) -> Path:
    p = path or default_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(asdict(cfg), f, indent=2)
    os.replace(tmp, p)
    return p


def mode_too_open(path: Path) -> bool:
    return bool(path.stat().st_mode & 0o077)
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
.venv/bin/python -m pytest tests/test_config.py -v
```

Expected: 7 passed.

- [ ] **Step 6: Commit**

```bash
git add src/memdeck/config.py tests/conftest.py tests/test_config.py
git commit -m "feat: config module with env overrides and atomic 0600 save"
```

---

### Task 3: Backend abstraction base (models, errors, ABC)

**Files:**
- Create: `src/memdeck/backends/__init__.py` (placeholder, filled in Task 6)
- Create: `src/memdeck/backends/base.py`
- Test: `tests/test_core.py` (model/serialization section)

**Interfaces:**
- Produces (in `memdeck.backends.base`):
  - `BackendCapabilities(server_side_filters=False, semantic_search=False, create=False, update=False, delete=False)` (frozen dataclass)
  - `MemoryRecord(id, content, metadata={}, created_at=None, updated_at=None, user_id=None, agent_id=None, hash=None)`
  - `MemoryFilters(category=None, category_key="category", date_from=None, date_to=None)` + `.active() -> bool`
  - `Page(items: list[MemoryRecord], total: int)`
  - `BackendError(message, detail=None)`; `NotFoundError(BackendError)`; `AuthError(BackendError)`; `UnsupportedSearchError(BackendError)`
  - `MemoryBackend` ABC with: `name: ClassVar[str]`, `capabilities()`, `list_memories(*, page=1, page_size=50, user_id=None, filters=None) -> Page`, `get_memory(mem_id) -> MemoryRecord`, `create_memory(*, content, user_id=None, agent_id=None, metadata=None) -> list[MemoryRecord]`, `update_memory(mem_id, *, content, metadata) -> MemoryRecord`, `delete_memory(mem_id) -> None`, `search_memories(*, query, user_id=None, limit=50) -> list[MemoryRecord]`
  - `record_to_json(record) -> dict` (dates as ISO 8601 with offset, `None` preserved) — lives in `core.py` but tested here.

- [ ] **Step 1: Write the failing tests** — `tests/test_core.py`

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
.venv/bin/python -m pytest tests/test_core.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'memdeck.backends'`.

- [ ] **Step 3: Implement `src/memdeck/backends/base.py`**

```python
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import ClassVar, Any


@dataclass(frozen=True)
class BackendCapabilities:
    server_side_filters: bool = False
    semantic_search: bool = False
    create: bool = False
    update: bool = False
    delete: bool = False


@dataclass
class MemoryRecord:
    id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    user_id: str | None = None
    agent_id: str | None = None
    hash: str | None = None


@dataclass
class MemoryFilters:
    category: str | None = None
    category_key: str = "category"
    date_from: date | None = None
    date_to: date | None = None

    def active(self) -> bool:
        return bool(self.category or self.date_from or self.date_to)


@dataclass
class Page:
    items: list[MemoryRecord]
    total: int


class BackendError(Exception):
    def __init__(self, message: str, detail: str | None = None):
        super().__init__(message)
        self.message = message
        self.detail = detail


class NotFoundError(BackendError):
    pass


class AuthError(BackendError):
    pass


class UnsupportedSearchError(BackendError):
    pass


class MemoryBackend(ABC):
    name: ClassVar[str] = "abstract"

    @abstractmethod
    def capabilities(self) -> BackendCapabilities: ...

    @abstractmethod
    def list_memories(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        user_id: str | None = None,
        filters: MemoryFilters | None = None,
    ) -> Page: ...

    @abstractmethod
    def get_memory(self, mem_id: str) -> MemoryRecord: ...

    @abstractmethod
    def create_memory(
        self,
        *,
        content: str,
        user_id: str | None = None,
        agent_id: str | None = None,
        metadata: dict | None = None,
    ) -> list[MemoryRecord]: ...

    @abstractmethod
    def update_memory(self, mem_id: str, *, content: str, metadata: dict) -> MemoryRecord: ...

    @abstractmethod
    def delete_memory(self, mem_id: str) -> None: ...

    @abstractmethod
    def search_memories(
        self, *, query: str, user_id: str | None = None, limit: int = 50
    ) -> list[MemoryRecord]: ...
```

Create empty `src/memdeck/backends/__init__.py`:

```python
from memdeck.backends.base import (
    AuthError,
    BackendCapabilities,
    BackendError,
    MemoryBackend,
    MemoryFilters,
    MemoryRecord,
    NotFoundError,
    Page,
    UnsupportedSearchError,
)

__all__ = [
    "AuthError",
    "BackendCapabilities",
    "BackendError",
    "MemoryBackend",
    "MemoryFilters",
    "MemoryRecord",
    "NotFoundError",
    "Page",
    "UnsupportedSearchError",
]
```

(The registry entry for mem0 is added in Task 6.)

Create `src/memdeck/core.py` with only the serializer for now:

```python
from memdeck.backends.base import MemoryRecord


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
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
.venv/bin/python -m pytest tests/test_core.py -v
```

Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add src/memdeck/backends src/memdeck/core.py tests/test_core.py
git commit -m "feat: backend abstraction base with canonical record model"
```

---

### Task 4: Fake backend (reference implementation + test fixture)

**Files:**
- Create: `tests/fake_backend.py`
- Test: `tests/test_fake_backend.py`

**Interfaces:**
- Produces: `FakeBackend(records: list[MemoryRecord] | None = None, caps: BackendCapabilities = ...) -> MemoryBackend` — in-memory CRUD; `caps` is configurable so core tests can toggle `server_side_filters`/`semantic_search`. Exposed to other test modules as the pytest fixture `fake` in `tests/conftest.py`.

- [ ] **Step 1: Write the failing tests** — `tests/test_fake_backend.py`

```python
from datetime import datetime, timezone

from memdeck.backends.base import BackendCapabilities, MemoryRecord, NotFoundError

from fake_backend import FakeBackend


def make_records():
    return [
        MemoryRecord(id="1", content="alpha", metadata={"category": "a"},
                     created_at=datetime(2026, 8, 18, 10, 0, tzinfo=timezone.utc)),
        MemoryRecord(id="2", content="beta", metadata={"category": "b"},
                     created_at=datetime(2026, 8, 19, 10, 0, tzinfo=timezone.utc)),
    ]


def test_list_and_pagination():
    be = FakeBackend(make_records())
    page = be.list_memories(page=1, page_size=1)
    assert [r.id for r in page.items] == ["1"]
    assert page.total == 2


def test_get_create_update_delete_roundtrip():
    be = FakeBackend(make_records())
    assert be.get_memory("1").content == "alpha"
    created = be.create_memory(content="gamma", user_id="u")
    assert len(created) == 1 and created[0].content == "gamma"
    gid = created[0].id
    updated = be.update_memory(gid, content="gamma2", metadata={"category": "c"})
    assert updated.content == "gamma2"
    be.delete_memory(gid)
    try:
        be.get_memory(gid)
        raise AssertionError("expected NotFoundError")
    except NotFoundError:
        pass


def test_search_substring():
    be = FakeBackend(make_records(), caps=BackendCapabilities(semantic_search=True, create=True,
                                                              update=True, delete=True))
    hits = be.search_memories(query="alph")
    assert [r.id for r in hits] == ["1"]
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
.venv/bin/python -m pytest tests/test_fake_backend.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'fake_backend'`.

- [ ] **Step 3: Implement `tests/fake_backend.py`**

```python
from __future__ import annotations

from datetime import datetime, timezone

from memdeck.backends.base import (
    BackendCapabilities,
    MemoryBackend,
    MemoryFilters,
    MemoryRecord,
    NotFoundError,
    Page,
)

DEFAULT_CAPS = BackendCapabilities(
    server_side_filters=False,
    semantic_search=True,
    create=True,
    update=True,
    delete=True,
)


def _matches(record: MemoryRecord, filters: MemoryFilters) -> bool:
    if filters.category is not None and record.metadata.get(filters.category_key) != filters.category:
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

    def create_memory(self, *, content, user_id=None, agent_id=None, metadata=None) -> list[MemoryRecord]:
        mem_id = str(self._next_id)
        self._next_id += 1
        now = datetime.now(timezone.utc)
        record = MemoryRecord(
            id=mem_id, content=content, metadata=metadata or {}, created_at=now,
            updated_at=now, user_id=user_id, agent_id=agent_id,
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
```

- [ ] **Step 4: Replace `tests/conftest.py` with the complete merged version**

```python
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # tests import fake_backend directly

from fake_backend import FakeBackend


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("MEMDECK_"):
            monkeypatch.delenv(key, raising=False)


@pytest.fixture
def fake():
    return FakeBackend()
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
.venv/bin/python -m pytest tests/test_fake_backend.py -v
```

Expected: 3 passed.

- [ ] **Step 6: Commit**

```bash
git add tests/fake_backend.py tests/test_fake_backend.py tests/conftest.py
git commit -m "test: in-memory fake backend as reference implementation"
```

---

### Task 5: Query engine (capability-driven filtering and pagination)

**Files:**
- Modify: `src/memdeck/core.py`
- Test: `tests/test_core.py` (append)

**Interfaces:**
- Consumes: `MemoryBackend`, `MemoryFilters`, `Page` from Task 3; `FakeBackend` from Task 4.
- Produces: `QueryEngine(backend)` with `list(*, page=1, page_size=50, user_id=None, filters=None) -> Page`, `get(mem_id)`, `create(*, content, user_id=None, agent_id=None, metadata=None) -> list[MemoryRecord]`, `update(mem_id, *, content, metadata)`, `delete(mem_id)`, `search(*, query, user_id=None, limit=50)` (raises `UnsupportedSearchError` when capability off). Constants `FETCH_PAGE_SIZE = 100`, `MAX_FETCH_PAGES = 50`.

- [ ] **Step 1: Write the failing tests** — append to `tests/test_core.py`

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
.venv/bin/python -m pytest tests/test_core.py -v
```

Expected: new tests FAIL — `ImportError: cannot import name 'QueryEngine'`.

- [ ] **Step 3: Implement — append to `src/memdeck/core.py`** (final version; merge the import lines with the existing ones at the top of the file)

```python
from datetime import datetime, time

from memdeck.backends.base import (
    MemoryBackend,
    MemoryFilters,
    MemoryRecord,
    Page,
    UnsupportedSearchError,
)

FETCH_PAGE_SIZE = 100
MAX_FETCH_PAGES = 50


def _matches_filters(record: MemoryRecord, filters: MemoryFilters, local_tz) -> bool:
    if filters.category is not None and record.metadata.get(filters.category_key) != filters.category:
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

    def list(self, *, page: int = 1, page_size: int = 50,
             user_id: str | None = None, filters: MemoryFilters | None = None) -> Page:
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
            page = self.backend.list_memories(
                page=p, page_size=FETCH_PAGE_SIZE, user_id=user_id
            )
            out.extend(page.items)
            if len(page.items) < FETCH_PAGE_SIZE:
                break
        return out

    def get(self, mem_id: str) -> MemoryRecord:
        return self.backend.get_memory(mem_id)

    def create(self, *, content: str, user_id: str | None = None,
               agent_id: str | None = None, metadata: dict | None = None) -> list[MemoryRecord]:
        return self.backend.create_memory(
            content=content, user_id=user_id, agent_id=agent_id, metadata=metadata
        )

    def update(self, mem_id: str, *, content: str, metadata: dict) -> MemoryRecord:
        return self.backend.update_memory(mem_id, content=content, metadata=metadata)

    def delete(self, mem_id: str) -> None:
        self.backend.delete_memory(mem_id)

    def search(self, *, query: str, user_id: str | None = None,
               limit: int = 50) -> list[MemoryRecord]:
        if not self.backend.capabilities().semantic_search:
            raise UnsupportedSearchError("backend does not support search")
        return self.backend.search_memories(query=query, user_id=user_id, limit=limit)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
.venv/bin/python -m pytest tests/test_core.py -v
```

Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add src/memdeck/core.py tests/test_core.py
git commit -m "feat: capability-driven query engine with local filter fallback"
```

---

### Task 6: mem0 adapter + backend registry

**Files:**
- Create: `src/memdeck/backends/mem0.py`
- Modify: `src/memdeck/backends/__init__.py`
- Test: `tests/test_mem0_backend.py`

**Interfaces:**
- Consumes: `Mem0Settings` from Task 2, base types from Task 3.
- Produces: `Mem0Backend(settings: Mem0Settings)`; `REGISTRY: dict[str, type]` and `build_backend(cfg: Config) -> MemoryBackend` in `memdeck.backends`. Capabilities: `server_side_filters=False, semantic_search=True, create=True, update=True, delete=True`.

- [ ] **Step 1: Write the failing tests** — `tests/test_mem0_backend.py`

```python
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from memdeck.backends import build_backend
from memdeck.backends.base import AuthError, BackendError, NotFoundError
from memdeck.config import Config, Mem0Settings

API_KEY = "test-key-123"

MEMORIES = {
    "m1": {
        "id": "m1", "memory": "likes tea", "metadata": {"category": "preference"},
        "created_at": "2026-08-19T06:51:16.440734Z", "updated_at": "2026-08-19T06:51:16.440734Z",
        "user_id": "u1", "agent_id": "a1", "hash": "h1",
    },
    "m2": {
        "id": "m2", "memory": "no tz info", "metadata": {},
        "created_at": "2026-08-18T08:00:00", "updated_at": "2026-08-18T08:00:00",
        "user_id": "u1",
    },
}


class MockMem0(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_auth(self):
        if self.headers.get("Authorization") != f"Bearer {API_KEY}":
            self._json({"error": "unauthorized"}, 401)
            return False
        return True

    def do_GET(self):
        if not self._check_auth():
            return
        if self.path.startswith("/v1/memories/search"):
            q = self.path.split("query=")[1].split("&")[0]
            hits = [m for m in MEMORIES.values() if q.lower() in m["memory"].lower()]
            self._json({"results": hits})
        elif self.path.startswith("/v1/memories/"):
            mem_id = self.path.rsplit("/", 1)[1].split("?")[0]
            if mem_id in MEMORIES:
                self._json(MEMORIES[mem_id])
            else:
                self._json({"error": "not found"}, 404)
        elif self.path.startswith("/v1/memories"):
            self._json({"results": list(MEMORIES.values()), "total": len(MEMORIES)})

    def do_POST(self):
        if not self._check_auth():
            return
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length))
        assert "messages" in body  # mem0 wire format
        new = {
            "id": "m3", "memory": body["messages"][0]["content"], "metadata": {},
            "created_at": "2026-08-20T00:00:00Z", "updated_at": "2026-08-20T00:00:00Z",
        }
        self._json({"results": [new]})

    def do_PUT(self):
        if not self._check_auth():
            return
        mem_id = self.path.rsplit("/", 1)[1]
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length))
        MEMORIES[mem_id]["memory"] = body["memory"]
        MEMORIES[mem_id]["metadata"] = body.get("metadata", {})
        self._json(MEMORIES[mem_id])

    def do_DELETE(self):
        if not self._check_auth():
            return
        self._json({"ok": True})


@pytest.fixture
def mem0_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockMem0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def backend(mem0_url):
    return build_backend(Config(mem0=Mem0Settings(host=mem0_url, api_key=API_KEY)))


def test_capabilities(mem0_url):
    caps = backend(mem0_url).capabilities()
    assert caps.semantic_search and caps.create and caps.update and caps.delete
    assert not caps.server_side_filters


def test_list_parses_z_suffix_utc(mem0_url):
    page = backend(mem0_url).list_memories(page=1, page_size=50)
    m1 = next(r for r in page.items if r.id == "m1")
    assert m1.created_at.utcoffset().total_seconds() == 0
    assert m1.content == "likes tea" and m1.hash == "h1"


def test_naive_timestamp_assumed_utc(mem0_url):
    page = backend(mem0_url).list_memories(page=1, page_size=50)
    m2 = next(r for r in page.items if r.id == "m2")
    assert m2.created_at.utcoffset().total_seconds() == 0


def test_get_not_found(mem0_url):
    with pytest.raises(NotFoundError):
        backend(mem0_url).get_memory("missing")


def test_bad_key_raises_auth_error(mem0_url):
    be = build_backend(Config(mem0=Mem0Settings(host=mem0_url, api_key="wrong")))
    with pytest.raises(AuthError):
        be.list_memories()


def test_unreachable_raises_backend_error():
    be = build_backend(Config(mem0=Mem0Settings(host="http://127.0.0.1:1", api_key="k")))
    with pytest.raises(BackendError):
        be.list_memories()


def test_search_and_create(mem0_url):
    be = backend(mem0_url)
    hits = be.search_memories(query="tea")
    assert [r.id for r in hits] == ["m1"]
    created = be.create_memory(content="new fact", user_id="u1")
    assert created[0].content == "new fact"


def test_update_and_delete(mem0_url):
    be = backend(mem0_url)
    updated = be.update_memory("m1", content="likes coffee", metadata={"category": "preference"})
    assert updated.content == "likes coffee"
    be.delete_memory("m1")
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
.venv/bin/python -m pytest tests/test_mem0_backend.py -v
```

Expected: FAIL — `ImportError: cannot import name 'build_backend'`.

- [ ] **Step 3: Implement `src/memdeck/backends/mem0.py`**

```python
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from memdeck.backends.base import (
    AuthError,
    BackendCapabilities,
    BackendError,
    MemoryBackend,
    MemoryFilters,
    MemoryRecord,
    NotFoundError,
    Page,
)
from memdeck.config import Mem0Settings

TIMEOUT = 30


def _parse_mem0_time(ts: str | None) -> datetime | None:
    """Parse mem0 timestamps: '2026-08-19T06:51:16.440734Z' (UTC) or naive ISO (assumed UTC)."""
    if not ts:
        return None
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class Mem0Backend(MemoryBackend):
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

    # -- HTTP plumbing ---------------------------------------------------

    def _api(self, method: str, path: str, body=None, params=None) -> dict:
        url = self.settings.host.rstrip("/") + path
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            try:
                payload = json.loads(raw)
            except Exception:
                payload = {"error": raw}
            if e.code in (401, 403):
                raise AuthError("mem0 rejected the credentials", detail=str(payload)) from e
            if e.code == 404:
                raise NotFoundError(f"memory not found: {path}") from e
            raise BackendError(f"mem0 HTTP {e.code}", detail=str(payload)) from e
        except urllib.error.URLError as e:
            raise BackendError(f"cannot reach mem0 server: {e.reason}") from e

    @staticmethod
    def _to_record(d: dict) -> MemoryRecord:
        return MemoryRecord(
            id=str(d["id"]),
            content=d.get("memory", ""),
            metadata=d.get("metadata") or {},
            created_at=_parse_mem0_time(d.get("created_at")),
            updated_at=_parse_mem0_time(d.get("updated_at")),
            user_id=d.get("user_id"),
            agent_id=d.get("agent_id"),
            hash=d.get("hash"),
        )

    # -- MemoryBackend ---------------------------------------------------

    def list_memories(self, *, page=1, page_size=50, user_id=None,
                      filters: MemoryFilters | None = None) -> Page:
        payload = self._api(
            "GET", "/v1/memories/",
            params={"page": page, "page_size": page_size, "user_id": user_id},
        )
        items = [self._to_record(m) for m in payload.get("results", [])]
        return Page(items=items, total=payload.get("total", len(items)))

    def get_memory(self, mem_id: str) -> MemoryRecord:
        return self._to_record(self._api("GET", f"/v1/memories/{mem_id}"))

    def create_memory(self, *, content, user_id=None, agent_id=None, metadata=None) -> list[MemoryRecord]:
        body: dict = {"messages": [{"role": "user", "content": content}]}
        if user_id:
            body["user_id"] = user_id
        if agent_id:
            body["agent_id"] = agent_id
        if metadata:
            body["metadata"] = metadata
        payload = self._api("POST", "/v1/memories/", body=body)
        return [self._to_record(m) for m in payload.get("results", [])]

    def update_memory(self, mem_id: str, *, content: str, metadata: dict) -> MemoryRecord:
        return self._to_record(
            self._api("PUT", f"/v1/memories/{mem_id}", body={"memory": content, "metadata": metadata})
        )

    def delete_memory(self, mem_id: str) -> None:
        self._api("DELETE", f"/v1/memories/{mem_id}")

    def search_memories(self, *, query: str, user_id=None, limit=50) -> list[MemoryRecord]:
        payload = self._api(
            "GET", "/v1/memories/search/",
            params={"query": query, "page_size": limit, "user_id": user_id},
        )
        return [self._to_record(m) for m in payload.get("results", [])]
```

Update `src/memdeck/backends/__init__.py` — append at the end:

```python
from memdeck.backends.mem0 import Mem0Backend

REGISTRY: dict[str, type[MemoryBackend]] = {
    "mem0": Mem0Backend,
}


def build_backend(cfg) -> MemoryBackend:
    try:
        cls = REGISTRY[cfg.backend]
    except KeyError:
        raise BackendError(f"unknown backend: {cfg.backend!r}") from None
    if cls is Mem0Backend:
        return Mem0Backend(cfg.mem0)
    return cls()
```

Add `Mem0Backend`, `REGISTRY`, `build_backend` to the module's `__all__`.

- [ ] **Step 4: Run tests to verify they pass**

```bash
.venv/bin/python -m pytest tests/test_mem0_backend.py -v
```

Expected: 8 passed.

- [ ] **Step 5: Commit**

```bash
git add src/memdeck/backends tests/test_mem0_backend.py
git commit -m "feat: mem0 REST adapter with typed errors and backend registry"
```

---

### Task 7: HTTP server — canonical API routing and error mapping

**Files:**
- Create: `src/memdeck/server.py`
- Test: `tests/test_server.py`

**Interfaces:**
- Consumes: `Config`/`load_config`/`save_config`/`is_complete`/`mode_too_open` (Task 2), `build_backend` (Task 6), `QueryEngine`/`record_to_json` (Tasks 3/5), base errors.
- Produces:
  - `AppState(config, config_file, backend_factory: Callable[[], MemoryBackend], force_setup=False)` with `.engine` (lazy `QueryEngine`), `.configured() -> bool`, `.setup_allowed() -> bool`, `.reload_config() -> None`, `.rebuild_backend() -> None`
  - `MemDeckServer(addr, state)` (ThreadingHTTPServer subclass; `daemon_threads = True`)
  - `run_server(host, port, config_path, open_browser=True, force_setup=False) -> None`
  - Routes: `GET /api/config`, `GET/POST /api/memories`, `GET/PUT/DELETE /api/memories/{id}`, `GET /api/search`. Security middleware and setup routes come in Tasks 8–9; static assets in Task 10.

- [ ] **Step 1: Write the failing tests** — `tests/test_server.py`

```python
import http.client
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from memdeck.backends.base import MemoryRecord
from memdeck.config import Config, Mem0Settings
from memdeck.server import AppState, MemDeckServer


def make_record(id_="1", content="hello", category=None):
    meta = {"category": category} if category else {}
    return MemoryRecord(id=id_, content=content, metadata=meta,
                        created_at=datetime(2026, 8, 19, tzinfo=timezone.utc), user_id="u1")


class ServerFixture:
    def __init__(self, records=None, configured=True, force_setup=False, tmp=None):
        from fake_backend import FakeBackend

        self.records = records if records is not None else [make_record()]
        cfg = Config(mem0=Mem0Settings(host="https://example", api_key="secret-key-123")) if configured else Config()
        self.state = AppState(
            config=cfg,
            config_file=tmp or Path("/tmp/memdeck-test-config.json"),
            backend_factory=lambda: FakeBackend(self.records),
            force_setup=force_setup,
        )
        self.server = MemDeckServer(("127.0.0.1", 0), self.state)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read().decode()
        conn.close()
        return resp.status, data


import pytest


@pytest.fixture
def srv():
    f = ServerFixture()
    yield f
    f.close()


def test_get_config_reports_capabilities_and_no_secret(srv):
    status, data = srv.request("GET", "/api/config")
    assert status == 200
    cfg = json.loads(data)
    assert cfg["backend"] == "fake"
    assert cfg["capabilities"]["semantic_search"] is True
    assert cfg["user_id"] == "u1"
    assert "secret-key-123" not in data


def test_list_memories_envelope(srv):
    status, data = srv.request("GET", "/api/memories?page=1&page_size=10")
    assert status == 200
    payload = json.loads(data)
    assert payload["total"] == 1
    assert payload["results"][0]["content"] == "hello"
    assert payload["results"][0]["created_at"].startswith("2026-08-19T")


def test_get_single_memory(srv):
    status, data = srv.request("GET", "/api/memories/1")
    assert status == 200
    assert json.loads(data)["content"] == "hello"


def test_get_missing_memory_404(srv):
    status, _ = srv.request("GET", "/api/memories/nope")
    assert status == 404


def test_post_creates_memory(srv):
    body = json.dumps({"content": "created", "user_id": "u1"})
    status, data = srv.request("POST", "/api/memories", body,
                               {"Content-Type": "application/json"})
    assert status == 200
    assert json.loads(data)["results"][0]["content"] == "created"


def test_put_updates_memory(srv):
    body = json.dumps({"content": "edited", "metadata": {}})
    status, data = srv.request("PUT", "/api/memories/1", body,
                               {"Content-Type": "application/json"})
    assert status == 200
    assert json.loads(data)["content"] == "edited"


def test_delete_memory(srv):
    status, _ = srv.request("DELETE", "/api/memories/1")
    assert status == 200


def test_search(srv):
    status, data = srv.request("GET", "/api/search?q=hello")
    assert status == 200
    assert len(json.loads(data)["results"]) == 1


def test_unknown_route_404(srv):
    status, _ = srv.request("GET", "/api/nothing")
    assert status == 404
```

Note: these requests omit `Host` override and mutation guards — `http.client` sends a correct `Host: 127.0.0.1:PORT`, and the security middleware added in Task 8 must accept these (documented there). If Task 7 is implemented before Task 8, no guards exist yet and these pass trivially.

- [ ] **Step 2: Run tests to verify they fail**

```bash
.venv/bin/python -m pytest tests/test_server.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'memdeck.server'`.

- [ ] **Step 3: Implement `src/memdeck/server.py`** (first slice: routing + errors)

```python
from __future__ import annotations

import json
import threading
import urllib.parse
from dataclasses import field
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from memdeck.backends.base import (
    AuthError,
    BackendError,
    MemoryBackend,
    MemoryFilters,
    NotFoundError,
    UnsupportedSearchError,
)
from memdeck.backends import build_backend
from memdeck.config import Config, is_complete, load_config
from memdeck.core import QueryEngine, record_to_json


class AppState:
    def __init__(
        self,
        config: Config,
        config_file: Path,
        backend_factory: Callable[[], MemoryBackend],
        force_setup: bool = False,
    ) -> None:
        self.config = config
        self.config_file = config_file
        self.backend_factory = backend_factory
        self.force_setup = force_setup
        self._backend: MemoryBackend | None = None

    @property
    def engine(self) -> QueryEngine:
        if self._backend is None:
            self._backend = self.backend_factory()
        return QueryEngine(self._backend)

    def configured(self) -> bool:
        return is_complete(self.config)

    def setup_allowed(self) -> bool:
        return self.force_setup or not self.configured()

    def reload_config(self) -> None:
        self.config = load_config(self.config_file)
        self.rebuild_backend()

    def rebuild_backend(self) -> None:
        self._backend = None


class MemDeckServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr, state: AppState) -> None:
        super().__init__(addr, Handler)
        self.app_state = state


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    # -- helpers ----------------------------------------------------------

    @property
    def state(self) -> AppState:
        return self.server.app_state

    def _send_json(self, data, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, message: str, detail: str | None = None) -> None:
        payload: dict = {"message": message}
        if detail:
            payload["detail"] = detail
        self._send_json({"error": payload}, status)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        return json.loads(raw)

    def _handle_backend_error(self, e: BackendError) -> None:
        if isinstance(e, NotFoundError):
            self._error(404, e.message, e.detail)
        elif isinstance(e, AuthError):
            self._error(502, e.message, "Check the API key in setup")
        elif isinstance(e, UnsupportedSearchError):
            self._error(501, e.message, e.detail)
        else:
            self._error(502, e.message, e.detail)

    # -- routing ----------------------------------------------------------

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
        path = parsed.path
        try:
            if path == "/api/config":
                self._send_config()
            elif path == "/api/memories":
                self._list_memories(params)
            elif path.startswith("/api/memories/"):
                mem_id = path[len("/api/memories/"):]
                self._send_json(record_to_json(self.state.engine.get(mem_id)))
            elif path == "/api/search":
                self._search(params)
            else:
                self._error(404, "not found")
        except BackendError as e:
            self._handle_backend_error(e)

    def do_POST(self):
        try:
            body = self._read_json_body()
        except json.JSONDecodeError:
            self._error(400, "request body is not valid JSON")
            return
        try:
            if self.path == "/api/memories":
                records = self.state.engine.create(
                    content=body.get("content", ""),
                    user_id=body.get("user_id"),
                    agent_id=body.get("agent_id"),
                    metadata=body.get("metadata"),
                )
                self._send_json({"results": [record_to_json(r) for r in records]})
            else:
                self._error(404, "not found")
        except BackendError as e:
            self._handle_backend_error(e)

    def do_PUT(self):
        try:
            body = self._read_json_body()
        except json.JSONDecodeError:
            self._error(400, "request body is not valid JSON")
            return
        try:
            if self.path.startswith("/api/memories/"):
                mem_id = self.path[len("/api/memories/"):]
                record = self.state.engine.update(
                    mem_id, content=body.get("content", ""), metadata=body.get("metadata") or {}
                )
                self._send_json(record_to_json(record))
            else:
                self._error(404, "not found")
        except BackendError as e:
            self._handle_backend_error(e)

    def do_DELETE(self):
        try:
            if self.path.startswith("/api/memories/"):
                mem_id = self.path[len("/api/memories/"):]
                self.state.engine.delete(mem_id)
                self._send_json({"ok": True})
            else:
                self._error(404, "not found")
        except BackendError as e:
            self._handle_backend_error(e)

    # -- endpoint bodies ----------------------------------------------------

    def _send_config(self):
        caps = self.state.engine.backend.capabilities()
        cfg = self.state.config
        self._send_json(
            {
                "backend": cfg.backend,
                "capabilities": {
                    "server_side_filters": caps.server_side_filters,
                    "semantic_search": caps.semantic_search,
                    "create": caps.create,
                    "update": caps.update,
                    "delete": caps.delete,
                },
                "user_id": cfg.mem0.user_id or None,
                "agent_id": cfg.mem0.agent_id or None,
                "host": cfg.mem0.host or None,
                "category_key": cfg.ui.category_key,
            }
        )

    def _list_memories(self, params):
        page = max(1, int(params.get("page", 1)))
        page_size = max(1, min(200, int(params.get("page_size", 50))))
        try:
            filters = MemoryFilters(
                category=params.get("category"),
                category_key=self.state.config.ui.category_key,
                date_from=date.fromisoformat(params["date_from"]) if "date_from" in params else None,
                date_to=date.fromisoformat(params["date_to"]) if "date_to" in params else None,
            )
        except ValueError:
            self._error(400, "invalid date filter; expected YYYY-MM-DD")
            return
        result = self.state.engine.list(
            page=page,
            page_size=page_size,
            user_id=params.get("user_id") or self.state.config.mem0.user_id or None,
            filters=filters,
        )
        self._send_json(
            {
                "results": [record_to_json(r) for r in result.items],
                "total": result.total,
                "page": page,
                "page_size": page_size,
            }
        )

    def _search(self, params):
        query = params.get("q", "")
        records = self.state.engine.search(
            query=query,
            user_id=params.get("user_id") or self.state.config.mem0.user_id or None,
        )
        self._send_json({"results": [record_to_json(r) for r in records]})


def run_server(host: str, port: int, config_path: str | None,
               open_browser: bool = True, force_setup: bool = False) -> None:
    from memdeck.config import default_path

    path = Path(config_path) if config_path else None
    config = load_config(path)
    file = path if path is not None else default_path()

    def factory() -> MemoryBackend:
        return build_backend(load_config(path))

    state = AppState(config=config, config_file=file, backend_factory=factory, force_setup=force_setup)
    server = MemDeckServer((host, port), state)
    print(f"memdeck listening on http://{host}:{port}")
    if open_browser:
        import webbrowser

        def _open():
            import time

            time.sleep(0.5)
            webbrowser.open(f"http://{'localhost' if host == '127.0.0.1' else host}:{port}")

        threading.Thread(target=_open, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
.venv/bin/python -m pytest tests/test_server.py -v
```

Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add src/memdeck/server.py tests/test_server.py
git commit -m "feat: HTTP server with canonical API routing and error mapping"
```

---

### Task 8: Security middleware (Host, Origin, Sec-Fetch-Site, Content-Type; no CORS)

**Files:**
- Modify: `src/memdeck/server.py`
- Test: `tests/test_server.py` (append)

**Interfaces:**
- Consumes: Task 7 server classes.
- Produces: `Handler._host_allowed() -> bool` (Host header in allowed set), `Handler._mutation_allowed() -> bool` (Origin/`Sec-Fetch-Site`/Content-Type checks for POST/PUT/DELETE), allowed-host set built from the bound address + port. No `Access-Control-*` headers are ever sent.

- [ ] **Step 1: Write the failing tests** — append to `tests/test_server.py`

```python
def test_bad_host_header_403(srv):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port)
    conn.putrequest("GET", "/api/config", skip_host=True)
    conn.putheader("Host", "evil.example.com")
    conn.endheaders()
    resp = conn.getresponse()
    assert resp.status == 403
    conn.close()


def test_localhost_host_accepted(srv):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port)
    conn.putrequest("GET", "/api/config", skip_host=True)
    conn.putheader("Host", f"localhost:{srv.port}")
    conn.endheaders()
    resp = conn.getresponse()
    assert resp.status == 200
    conn.close()


def test_cross_origin_mutation_403(srv):
    body = json.dumps({"content": "x"})
    status, _ = srv.request("POST", "/api/memories", body, {
        "Content-Type": "application/json",
        "Origin": "http://evil.example.com",
    })
    assert status == 403


def test_same_origin_mutation_allowed(srv):
    body = json.dumps({"content": "x"})
    status, _ = srv.request("POST", "/api/memories", body, {
        "Content-Type": "application/json",
        "Origin": f"http://localhost:{srv.port}",
    })
    assert status == 200


def test_cross_site_fetch_metadata_403(srv):
    body = json.dumps({"content": "x"})
    status, _ = srv.request("POST", "/api/memories", body, {
        "Content-Type": "application/json",
        "Sec-Fetch-Site": "cross-site",
    })
    assert status == 403


def test_mutation_requires_json_content_type(srv):
    status, _ = srv.request("POST", "/api/memories", "content=x",
                            {"Content-Type": "text/plain"})
    assert status == 403


def test_no_cors_headers_in_response(srv):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port)
    conn.request("GET", "/api/config")
    resp = conn.getresponse()
    assert "access-control-allow-origin" not in {k.lower() for k in resp.getheaders()}
    conn.close()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
.venv/bin/python -m pytest tests/test_server.py -v -k "host or origin or cors or content_type or fetch"
```

Expected: the 7 new tests FAIL (403 expected, 200/404 received).

- [ ] **Step 3: Implement the middleware in `src/memdeck/server.py`**

Add to `MemDeckServer`:

```python
class MemDeckServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr, state: AppState) -> None:
        super().__init__(addr, Handler)
        self.app_state = state
        host, port = addr
        names = {"localhost", "127.0.0.1", "[::1]", host}
        self.allowed_hosts = {f"{name}:{port}" for name in names}
```

Add to `Handler`:

```python
    def _host_allowed(self) -> bool:
        host = self.headers.get("Host", "")
        return host in self.server.allowed_hosts

    def _mutation_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is not None:
            port = self.server.server_address[1]
            allowed_origins = {
                f"http://localhost:{port}",
                f"http://127.0.0.1:{port}",
                f"http://[::1]:{port}",
            }
            if origin not in allowed_origins:
                return False
        site = self.headers.get("Sec-Fetch-Site")
        if site is not None and site not in ("same-origin", "none"):
            return False
        content_type = self.headers.get("Content-Type", "")
        if content_type.split(";")[0].strip().lower() != "application/json":
            return False
        return True
```

Wire the guards at the top of each verb method (replace the method bodies' first lines):

```python
    def do_GET(self):
        if not self._host_allowed():
            self._error(403, "host header not allowed")
            return
        ...  # existing body

    def do_POST(self):
        if not self._host_allowed():
            self._error(403, "host header not allowed")
            return
        if not self._mutation_allowed():
            self._error(403, "mutation request not allowed")
            return
        ...

    # do_PUT and do_DELETE get the same two guards as do_POST
```

(Simplify `_mutation_allowed`'s origin set to the explicit three-entry form above; drop the unused `allowed` set if the linter flags it.)

- [ ] **Step 4: Run the full server suite**

```bash
.venv/bin/python -m pytest tests/test_server.py -v
```

Expected: 17 passed (10 old + 7 new). The old tests still pass because `http.client` sends a valid Host and mutations there carry `Content-Type: application/json`.

- [ ] **Step 5: Commit**

```bash
git add src/memdeck/server.py tests/test_server.py
git commit -m "feat: local service hardening (host/origin/fetch-site/content-type)"
```

---

### Task 9: Setup wizard endpoints (status/test/complete with gating)

**Files:**
- Modify: `src/memdeck/server.py`
- Test: `tests/test_server.py` (append)

**Interfaces:**
- Consumes: `AppState.setup_allowed()`, `save_config`, `build_backend` (Tasks 2/6/7).
- Produces:
  - `GET /api/setup/status` → `{"needed": bool, "backends": ["mem0"], "prefilled": {"host", "user_id", "agent_id", "category_key"}}` (never includes the api key)
  - `POST /api/setup/test` body `{"backend","host","api_key","user_id","agent_id","category_key"}` → `{"ok": true}` or 400 `{"error": ...}`
  - `POST /api/setup/complete` (same body) → validates, `save_config` (atomic 0600), `state.reload_config()`, then `{"ok": true}`; **403 when `not state.setup_allowed()`**

- [ ] **Step 1: Write the failing tests** — append to `tests/test_server.py`

```python
def test_setup_status_when_unconfigured(tmp_path):
    f = ServerFixture(configured=False, tmp=tmp_path / "config.json")
    try:
        status, data = f.request("GET", "/api/setup/status")
        assert status == 200
        payload = json.loads(data)
        assert payload["needed"] is True
        assert payload["backends"] == ["mem0"]
        assert "api_key" not in json.dumps(payload)
    finally:
        f.close()


def test_setup_status_when_configured(srv):
    status, data = srv.request("GET", "/api/setup/status")
    assert json.loads(data)["needed"] is False


def test_setup_complete_gated_when_configured(srv):
    body = json.dumps({"backend": "mem0", "host": "https://x", "api_key": "k2"})
    status, _ = srv.request("POST", "/api/setup/complete", body,
                            {"Content-Type": "application/json"})
    assert status == 403


def test_setup_complete_writes_config_and_reloads(tmp_path, monkeypatch):
    import memdeck.server as server_mod

    # The wizard probes the real backend; substitute a fake so no server is needed.
    monkeypatch.setattr(server_mod, "build_backend", lambda cfg: FakeBackend())
    f = ServerFixture(configured=False, tmp=tmp_path / "config.json")
    try:
        body = json.dumps({
            "backend": "mem0", "host": "https://real", "api_key": "new-key",
            "user_id": "u9", "agent_id": "a9", "category_key": "__strategy__",
        })
        status, data = f.request("POST", "/api/setup/complete", body,
                                 {"Content-Type": "application/json"})
        assert status == 200
        import stat as stat_m

        assert (tmp_path / "config.json").exists()
        assert stat_m.S_IMODE((tmp_path / "config.json").stat().st_mode) == 0o600
        assert f.state.configured() is True
        assert f.state.config.ui.category_key == "__strategy__"
        # gating flips on after configuration
        status, _ = f.request("POST", "/api/setup/complete", body,
                              {"Content-Type": "application/json"})
        assert status == 403
        # secret never echoed
        status, data = f.request("GET", "/api/config")
        assert "new-key" not in data
    finally:
        f.close()
```

(`from fake_backend import FakeBackend` is already importable via the conftest sys.path insert; add the import at the top of the file with the other test-module imports.)

- [ ] **Step 2: Run tests to verify they fail**

```bash
.venv/bin/python -m pytest tests/test_server.py -v -k setup
```

Expected: 4 FAIL (404s — routes don't exist).

- [ ] **Step 3: Implement in `src/memdeck/server.py`**

Add routes in `do_GET` (inside the try, before the final `else`):

```python
            elif path == "/api/setup/status":
                self._send_setup_status()
```

Add routes in `do_POST` (before the final `else`):

```python
            elif self.path == "/api/setup/test":
                self._setup_complete(body, save=False)
            elif self.path == "/api/setup/complete":
                self._setup_complete(body, save=True)
```

Implement the endpoint bodies:

```python
    def _send_setup_status(self):
        state = self.state
        cfg = state.config
        self._send_json(
            {
                "needed": not state.configured(),
                "backends": ["mem0"],
                "prefilled": {
                    "host": cfg.mem0.host,
                    "user_id": cfg.mem0.user_id,
                    "agent_id": cfg.mem0.agent_id,
                    "category_key": cfg.ui.category_key,
                },
            }
        )

    def _setup_complete(self, body: dict, save: bool) -> None:
        if not self.state.setup_allowed():
            self._error(403, "setup is not available while a configuration exists")
            return
        candidate = Config(
            backend=body.get("backend", "mem0"),
            mem0=Mem0Settings(
                host=body.get("host", ""),
                api_key=body.get("api_key", ""),
                user_id=body.get("user_id", ""),
                agent_id=body.get("agent_id", ""),
            ),
            ui=UISettings(category_key=body.get("category_key", "category")),
        )
        if not is_complete(candidate):
            self._error(400, "backend, host, and api_key are required")
            return
        try:
            probe = build_backend(candidate)
            probe.list_memories(page=1, page_size=1)
        except BackendError as e:
            self._error(400, e.message, e.detail)
            return
        if save:
            save_config(candidate, self.state.config_file)
            self.state.config = candidate
            self.state.rebuild_backend()
            self._send_json({"ok": True})
        else:
            self._send_json({"ok": True})
```

Update imports at the top of `server.py`:

```python
from memdeck.config import Config, Mem0Settings, UISettings, is_complete, load_config, save_config
```

Also add the startup permission warning inside `run_server` (after `config = load_config(path)`):

```python
    if file.exists() and mode_too_open(file):
        print(f"warning: {file} permissions are looser than 0600; tighten with: chmod 600 {file}")
```

(import `mode_too_open` alongside the other config imports.)

- [ ] **Step 4: Run tests to verify they pass**

```bash
.venv/bin/python -m pytest tests/test_server.py -v
```

Expected: 21 passed.

- [ ] **Step 5: Commit**

```bash
git add src/memdeck/server.py tests/test_server.py
git commit -m "feat: first-run setup wizard endpoints with security gating"
```

---

### Task 10: Static asset serving

**Files:**
- Create: `src/memdeck/web/index.html` (placeholder; replaced in Task 11)
- Create: `src/memdeck/web/app.js` (placeholder)
- Create: `src/memdeck/web/style.css` (placeholder)
- Modify: `src/memdeck/server.py`
- Test: `tests/test_server.py` (append)

**Interfaces:**
- Consumes: Task 7/8 server.
- Produces: `GET /` → index.html, `GET /app.js` → app.js, `GET /style.css` → style.css; content types `text/html`, `text/css`, `application/javascript`; any other path under `/` (non-API) → 404. Assets read via `importlib.resources.files("memdeck").joinpath("web", name)`.

- [ ] **Step 1: Write the failing tests** — append to `tests/test_server.py`

```python
def test_index_served_as_html(srv):
    status, data = srv.request("GET", "/")
    assert status == 200
    assert "<!DOCTYPE html>" in data


def test_js_asset_served(srv):
    status, _ = srv.request("GET", "/app.js")
    assert status == 200


def test_css_content_type(srv):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port)
    conn.request("GET", "/style.css")
    resp = conn.getresponse()
    assert resp.getheader("Content-Type", "").startswith("text/css")
    conn.close()


def test_unknown_static_path_404(srv):
    status, _ = srv.request("GET", "/../etc/passwd")
    assert status == 404
```

- [ ] **Step 2: Create placeholder assets**

`src/memdeck/web/index.html`:

```html
<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><title>MemDeck</title></head>
<body><p>MemDeck placeholder</p></body>
</html>
```

`src/memdeck/web/app.js`:

```javascript
// placeholder — filled in by the frontend task
```

`src/memdeck/web/style.css`:

```css
/* placeholder — filled in by the frontend task */
```

- [ ] **Step 3: Run tests to verify they fail**

```bash
.venv/bin/python -m pytest tests/test_server.py -v -k "index or asset or static"
```

Expected: FAIL (404 — routes don't exist).

- [ ] **Step 4: Implement static serving in `src/memdeck/server.py`**

Add import:

```python
from importlib import resources
```

Add to `do_GET` before the API routes:

```python
            if not path.startswith("/api/"):
                self._send_static(path)
                return
```

Implement:

```python
    STATIC_FILES = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/index.html": ("index.html", "text/html; charset=utf-8"),
        "/app.js": ("app.js", "application/javascript; charset=utf-8"),
        "/style.css": ("style.css", "text/css; charset=utf-8"),
    }

    def _send_static(self, path: str) -> None:
        entry = self.STATIC_FILES.get(path)
        if entry is None:
            self._error(404, "not found")
            return
        name, content_type = entry
        body = resources.files("memdeck").joinpath("web", name).read_text().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
```

(Declaring `STATIC_FILES` as a class attribute of `Handler`.)

- [ ] **Step 5: Run tests to verify they pass**

```bash
.venv/bin/python -m pytest tests/test_server.py -v
```

Expected: 25 passed. Note: `test_unknown_route_404` from Task 7 hits `/api/nothing` (still 404 via the API branch); `/../etc/passwd` is normalized by `urlparse` to a path not in `STATIC_FILES` → 404.

- [ ] **Step 6: Commit**

```bash
git add src/memdeck/web src/memdeck/server.py tests/test_server.py
git commit -m "feat: serve packaged web assets with fixed-name allowlist"
```

---

### Task 11: Frontend (English UI, dynamic categories, XSS-safe rendering, wizard)

**Files:**
- Modify: `src/memdeck/web/index.html` (replace placeholder)
- Modify: `src/memdeck/web/app.js` (replace placeholder)
- Modify: `src/memdeck/web/style.css` (replace placeholder)

**Interfaces:**
- Consumes: `/api/setup/status`, `/api/setup/test`, `/api/setup/complete`, `/api/config` (incl. `capabilities`, `category_key`), `/api/memories` (`results[].content/metadata/created_at`, envelope `total/page/page_size`), `/api/memories/{id}` (`content`), `/api/search`.
- Produces: complete single-page UI. No automated tests (accepted trade-off in the spec); verification is manual + the Task 10 static-serving tests.

- [ ] **Step 1: Write `src/memdeck/web/index.html`**

```html
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>MemDeck — Memory Manager</title>
<link rel="stylesheet" href="/style.css">
</head>
<body>
<div class="orb orb-1"></div>
<div class="orb orb-2"></div>
<div class="orb orb-3"></div>
<div class="orb orb-4"></div>

<!-- First-run setup wizard -->
<section id="setupView" class="setup" hidden>
  <div class="setup-card">
    <div class="logo"><span class="logo-dot"></span>MemDeck</div>
    <div class="subtitle">Connect your memory backend to get started</div>
    <div class="form-group">
      <label for="suBackend">Backend</label>
      <select id="suBackend"></select>
    </div>
    <div class="form-group">
      <label for="suHost">Server URL</label>
      <input type="text" id="suHost" placeholder="https://your-mem0-instance.example.com">
    </div>
    <div class="form-group">
      <label for="suKey">API key</label>
      <input type="password" id="suKey" placeholder="Stored locally, never sent anywhere else">
    </div>
    <div class="meta-grid">
      <div class="meta-card">
        <div class="meta-label">User ID (optional)</div>
        <input type="text" id="suUser">
      </div>
      <div class="meta-card">
        <div class="meta-label">Agent ID (optional)</div>
        <input type="text" id="suAgent">
      </div>
    </div>
    <div class="form-group">
      <label for="suCategoryKey">Category metadata key</label>
      <input type="text" id="suCategoryKey" value="category">
      <div class="hint">Use <code>__strategy__</code> for memories written by hermes-era agents</div>
    </div>
    <div class="setup-actions">
      <button class="btn" id="suTestBtn">Test connection</button>
      <button class="btn btn-primary" id="suSaveBtn">Save &amp; Start</button>
    </div>
    <div class="setup-msg" id="suMsg"></div>
  </div>
</section>

<!-- Main application -->
<div class="app" id="appView" hidden>
  <div class="sidebar">
    <div class="sidebar-header">
      <div class="logo"><span class="logo-dot"></span>MemDeck</div>
      <div class="subtitle">Your memories, your control</div>
      <button class="btn btn-primary" id="newBtn">+ New memory</button>
      <div class="search-box">
        <span class="search-icon">&#128269;</span>
        <input type="text" id="searchInput" placeholder="Semantic search...">
      </div>
      <div class="filter-row" id="filterRow"></div>
      <div class="date-filter">
        <div class="date-row">
          <div class="date-item"><label>From</label><input type="date" id="dateFrom"></div>
          <div class="date-sep">&rarr;</div>
          <div class="date-item"><label>To</label><input type="date" id="dateTo"></div>
          <button class="date-clear" id="dateClearBtn" title="Clear dates" disabled>&#10005;</button>
        </div>
        <div class="date-quick">
          <span class="quick-btn" data-range="today">Today</span>
          <span class="quick-btn" data-range="week">7 days</span>
          <span class="quick-btn" data-range="month">30 days</span>
          <span class="quick-btn" data-range="all">All</span>
        </div>
      </div>
      <div class="stats">
        <div class="stat-item"><div>Total</div><strong id="totalCount">--</strong></div>
        <div class="stat-item"><div>Page</div><strong id="pageInfo">-/-</strong></div>
      </div>
    </div>
    <div class="memory-list" id="memoryList"></div>
    <div class="pagination">
      <button id="prevBtn">&larr; Prev</button>
      <span id="pageLabel">Page 1</span>
      <button id="nextBtn">Next &rarr;</button>
    </div>
  </div>
  <div class="detail" id="detailPanel">
    <div class="empty-state">
      <div class="empty-icon">&#128173;</div>
      <div class="empty-text">Select a memory to view details</div>
    </div>
  </div>
</div>

<div class="toast" id="toast"></div>
<script src="/app.js"></script>
</body>
</html>
```

- [ ] **Step 2: Write `src/memdeck/web/app.js`**

```javascript
"use strict";

const PALETTE = ["#ec4899", "#8b5cf6", "#f59e0b", "#10b981", "#3b82f6", "#ef4444", "#14b8a6", "#6366f1"];

const state = {
  page: 1, totalPages: 1, filter: "all", memories: [], selectedId: null,
  searchMode: false, searchTimer: null, config: null, dateFrom: "", dateTo: "",
};

function esc(s) {
  const d = document.createElement("div");
  d.textContent = s == null ? "" : String(s);
  return d.innerHTML;
}

function hashColor(name) {
  let h = 5381;
  for (let i = 0; i < name.length; i++) h = ((h << 5) + h + name.charCodeAt(i)) >>> 0;
  return PALETTE[h % PALETTE.length];
}

function fmtTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function categoryOf(mem) {
  return (state.config && mem.metadata && mem.metadata[state.config.category_key]) || "Other";
}

function toast(msg, type = "success") {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = "toast show " + type;
  setTimeout(() => t.classList.remove("show"), 2500);
}

async function jfetch(url, options) {
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data.error && data.error.message) || `HTTP ${res.status}`);
  return data;
}

async function init() {
  let status;
  try {
    status = await jfetch("/api/setup/status");
  } catch (e) {
    toast("Cannot reach local server: " + e.message, "error");
    return;
  }
  if (status.needed) {
    renderSetup(status);
    return;
  }
  await enterApp();
}

function renderSetup(status) {
  const view = document.getElementById("setupView");
  view.hidden = false;
  const sel = document.getElementById("suBackend");
  sel.innerHTML = status.backends.map((b) => `<option value="${esc(b)}">${esc(b)}</option>`).join("");
  const p = status.prefilled || {};
  document.getElementById("suHost").value = p.host || "";
  document.getElementById("suUser").value = p.user_id || "";
  document.getElementById("suAgent").value = p.agent_id || "";
  document.getElementById("suCategoryKey").value = p.category_key || "category";

  function body() {
    return {
      backend: sel.value,
      host: document.getElementById("suHost").value.trim(),
      api_key: document.getElementById("suKey").value.trim(),
      user_id: document.getElementById("suUser").value.trim(),
      agent_id: document.getElementById("suAgent").value.trim(),
      category_key: document.getElementById("suCategoryKey").value.trim() || "category",
    };
  }
  function showMsg(text, ok) {
    const m = document.getElementById("suMsg");
    m.textContent = text;
    m.className = "setup-msg " + (ok ? "ok" : "err");
  }
  document.getElementById("suTestBtn").onclick = async () => {
    showMsg("Testing...", true);
    try {
      await jfetch("/api/setup/test", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body()) });
      showMsg("Connection OK", true);
    } catch (e) {
      showMsg("Failed: " + e.message, false);
    }
  };
  document.getElementById("suSaveBtn").onclick = async () => {
    try {
      await jfetch("/api/setup/complete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body()) });
      view.hidden = true;
      await enterApp();
    } catch (e) {
      showMsg("Failed: " + e.message, false);
    }
  };
}

async function enterApp() {
  state.config = await jfetch("/api/config");
  document.getElementById("appView").hidden = false;

  const input = document.getElementById("searchInput");
  if (!state.config.capabilities.semantic_search) {
    input.disabled = true;
    input.placeholder = "Search not supported by this backend";
  } else {
    input.addEventListener("input", (e) => {
      clearTimeout(state.searchTimer);
      state.searchTimer = setTimeout(() => {
        const q = e.target.value.trim();
        if (q.length >= 2) { state.searchMode = true; doSearch(q); }
        else { state.searchMode = false; state.page = 1; loadMemories(); }
      }, 400);
    });
  }

  document.getElementById("dateFrom").addEventListener("change", (e) => { state.dateFrom = e.target.value; state.page = 1; loadMemories(); });
  document.getElementById("dateTo").addEventListener("change", (e) => { state.dateTo = e.target.value; state.page = 1; loadMemories(); });
  document.getElementById("dateClearBtn").addEventListener("click", () => {
    state.dateFrom = ""; state.dateTo = "";
    document.getElementById("dateFrom").value = "";
    document.getElementById("dateTo").value = "";
    document.querySelectorAll(".quick-btn").forEach((b) => b.classList.remove("active"));
    document.getElementById("dateClearBtn").disabled = true;
    state.page = 1; loadMemories();
  });
  document.querySelectorAll(".quick-btn").forEach((btn) =>
    btn.addEventListener("click", () => quickDate(btn.dataset.range, btn))
  );
  document.getElementById("prevBtn").addEventListener("click", () => { if (state.page > 1) { state.page--; loadMemories(); } });
  document.getElementById("nextBtn").addEventListener("click", () => { if (state.page < state.totalPages) { state.page++; loadMemories(); } });
  document.getElementById("newBtn").addEventListener("click", showNewMemory);
  document.getElementById("memoryList").addEventListener("click", (e) => {
    const card = e.target.closest(".memory-card");
    if (card) selectMemory(card.dataset.id);
  });
  document.getElementById("detailPanel").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    if (btn.dataset.action === "save") saveMemory(btn.dataset.id);
    if (btn.dataset.action === "delete") deleteMemory(btn.dataset.id);
    if (btn.dataset.action === "create") createMemory();
  });

  loadMemories();
}

function quickDate(range, btn) {
  const today = new Date();
  const fmt = (d) => {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  };
  if (range === "today") { state.dateFrom = fmt(today); state.dateTo = fmt(today); }
  else if (range === "week") { const d = new Date(); d.setDate(d.getDate() - 6); state.dateFrom = fmt(d); state.dateTo = fmt(today); }
  else if (range === "month") { const d = new Date(); d.setDate(d.getDate() - 29); state.dateFrom = fmt(d); state.dateTo = fmt(today); }
  else { state.dateFrom = ""; state.dateTo = ""; }
  document.getElementById("dateFrom").value = state.dateFrom;
  document.getElementById("dateTo").value = state.dateTo;
  document.getElementById("dateClearBtn").disabled = !state.dateFrom && !state.dateTo;
  document.querySelectorAll(".quick-btn").forEach((b) => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
  state.page = 1;
  loadMemories();
}

async function loadMemories() {
  const listEl = document.getElementById("memoryList");
  listEl.innerHTML = '<div class="loading"><span class="spinner"></span>Loading...</div>';
  try {
    const params = new URLSearchParams({ page: state.page, page_size: 50 });
    if (state.config.user_id) params.set("user_id", state.config.user_id);
    if (state.filter !== "all") params.set("category", state.filter);
    if (state.dateFrom) params.set("date_from", state.dateFrom);
    if (state.dateTo) params.set("date_to", state.dateTo);
    const data = await jfetch("/api/memories?" + params);
    state.memories = data.results || [];
    const total = data.total != null ? data.total : state.memories.length;
    state.totalPages = Math.max(1, Math.ceil(total / 50));
    renderChips();
    renderList();
    updatePagination(total);
  } catch (e) {
    listEl.innerHTML = `<div class="loading err">Load failed: ${esc(e.message)}</div>`;
  }
}

async function doSearch(q) {
  const listEl = document.getElementById("memoryList");
  listEl.innerHTML = '<div class="loading"><span class="spinner"></span>Searching...</div>';
  try {
    const params = new URLSearchParams({ q });
    if (state.config.user_id) params.set("user_id", state.config.user_id);
    const data = await jfetch("/api/search?" + params);
    state.memories = data.results || [];
    if (state.filter !== "all") {
      const key = state.config.category_key;
      state.memories = state.memories.filter((m) => (m.metadata || {})[key] === state.filter);
    }
    state.page = 1;
    state.totalPages = 1;
    renderChips();
    renderList();
    updatePagination(state.memories.length);
  } catch (e) {
    listEl.innerHTML = `<div class="loading err">Search failed: ${esc(e.message)}</div>`;
  }
}

function renderChips() {
  const row = document.getElementById("filterRow");
  const values = new Set(state.memories.map((m) => categoryOf(m)));
  const chips = ["all", ...values];
  if (!chips.includes(state.filter)) state.filter = "all";
  row.innerHTML = chips
    .map((c) => {
      const label = c === "all" ? "All" : c;
      const active = c === state.filter ? "active" : "";
      return `<span class="filter-chip ${active}" data-cat="${esc(c)}">${esc(label)}</span>`;
    })
    .join("");
  row.querySelectorAll(".filter-chip").forEach((chip) =>
    chip.addEventListener("click", () => {
      state.filter = chip.dataset.cat;
      state.page = 1;
      if (state.searchMode) doSearch(document.getElementById("searchInput").value.trim());
      else loadMemories();
    })
  );
}

function renderList() {
  const listEl = document.getElementById("memoryList");
  if (state.memories.length === 0) {
    listEl.innerHTML = '<div class="empty-state" style="padding:40px"><div class="empty-icon">&#128465;</div><div class="empty-text">No memories found</div></div>';
    return;
  }
  listEl.innerHTML = state.memories
    .map((m) => {
      const cat = categoryOf(m);
      const color = hashColor(cat);
      const active = m.id === state.selectedId ? "active" : "";
      const preview = String(m.content || "").replace(/\n/g, " ").slice(0, 80);
      return `<div class="memory-card ${active}" data-id="${esc(m.id)}">
        <span class="card-stripe" style="background:${color}"></span>
        <div class="memory-card-title">${esc(preview)}</div>
        <div class="memory-card-meta">
          <span class="strategy-tag" style="color:${color};background:${color}1f">${esc(cat)}</span>
          <span>${esc(fmtTime(m.created_at))}</span>
        </div>
      </div>`;
    })
    .join("");
}

function updatePagination(total) {
  document.getElementById("totalCount").textContent = total;
  document.getElementById("pageInfo").textContent = state.searchMode ? "search" : `${state.page}/${state.totalPages}`;
  document.getElementById("pageLabel").textContent = state.searchMode ? "Search results" : `Page ${state.page}`;
  document.getElementById("prevBtn").disabled = state.page <= 1 || state.searchMode;
  document.getElementById("nextBtn").disabled = state.page >= state.totalPages || state.searchMode;
}

async function selectMemory(id) {
  state.selectedId = id;
  renderList();
  const detail = document.getElementById("detailPanel");
  detail.innerHTML = '<div class="loading"><span class="spinner"></span>Loading...</div>';
  try {
    const mem = await jfetch(`/api/memories/${encodeURIComponent(id)}`);
    renderDetail(mem);
  } catch (e) {
    detail.innerHTML = `<div class="loading err">Load failed: ${esc(e.message)}</div>`;
  }
}

function renderDetail(mem) {
  const detail = document.getElementById("detailPanel");
  const cat = (mem.metadata || {})[state.config.category_key] || "Other";
  const color = hashColor(cat);
  detail.innerHTML = `
    <div class="detail-header">
      <div class="detail-title-area">
        <span class="strategy-tag" style="color:${color};background:${color}1f">${esc(cat)}</span>
        <div class="detail-label">Memory content</div>
      </div>
      <div class="detail-actions">
        <button class="btn btn-danger" data-action="delete" data-id="${esc(mem.id)}">Delete</button>
        <button class="btn btn-primary" data-action="save" data-id="${esc(mem.id)}">Save</button>
      </div>
    </div>
    <div class="form-group">
      <label for="memContent">Content</label>
      <textarea id="memContent">${esc(mem.content || "")}</textarea>
    </div>
    <div class="detail-label" style="margin-bottom:10px">Metadata</div>
    <div class="meta-grid">
      <div class="meta-card"><div class="meta-label">Memory ID</div><div class="meta-value">${esc(mem.id)}</div></div>
      <div class="meta-card"><div class="meta-label">Hash</div><div class="meta-value">${esc(mem.hash || "-")}</div></div>
      <div class="meta-card"><div class="meta-label">Created</div><div class="meta-value">${esc(fmtTime(mem.created_at))}</div></div>
      <div class="meta-card"><div class="meta-label">Updated</div><div class="meta-value">${esc(fmtTime(mem.updated_at))}</div></div>
      <div class="meta-card"><div class="meta-label">User ID</div><div class="meta-value">${esc(mem.user_id || "-")}</div></div>
      <div class="meta-card"><div class="meta-label">Agent ID</div><div class="meta-value">${esc(mem.agent_id || "-")}</div></div>
    </div>
    <div class="form-group">
      <label for="memMetadata">Metadata (JSON)</label>
      <textarea id="memMetadata" class="mono">${esc(JSON.stringify(mem.metadata || {}, null, 2))}</textarea>
    </div>`;
}

async function saveMemory(id) {
  let metadata;
  try {
    metadata = JSON.parse(document.getElementById("memMetadata").value);
  } catch (e) {
    toast("Metadata is not valid JSON", "error");
    return;
  }
  try {
    await jfetch(`/api/memories/${encodeURIComponent(id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content: document.getElementById("memContent").value, metadata }),
    });
    toast("Saved");
    loadMemories();
  } catch (e) {
    toast("Save failed: " + e.message, "error");
  }
}

async function deleteMemory(id) {
  if (!confirm("Delete this memory? This cannot be undone.")) return;
  try {
    await jfetch(`/api/memories/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast("Deleted");
    state.selectedId = null;
    document.getElementById("detailPanel").innerHTML =
      '<div class="empty-state"><div class="empty-icon">&#128173;</div><div class="empty-text">Select a memory to view details</div></div>';
    loadMemories();
  } catch (e) {
    toast("Delete failed: " + e.message, "error");
  }
}

function showNewMemory() {
  state.selectedId = null;
  renderList();
  document.getElementById("detailPanel").innerHTML = `
    <div class="detail-header">
      <div class="detail-title-area">
        <span class="strategy-tag" style="color:#8b5cf6;background:rgba(139,92,246,0.12)">New</span>
        <div class="detail-label">Create a memory</div>
      </div>
      <div class="detail-actions">
        <button class="btn btn-primary" data-action="create">Create</button>
      </div>
    </div>
    <div class="form-group">
      <label for="newContent">Content</label>
      <textarea id="newContent" placeholder="What should be remembered?"></textarea>
    </div>
    <div class="meta-grid">
      <div class="meta-card"><div class="meta-label">User ID</div>
        <input type="text" id="newUserId" value="${esc(state.config.user_id || "")}"></div>
      <div class="meta-card"><div class="meta-label">Agent ID</div>
        <input type="text" id="newAgentId" value="${esc(state.config.agent_id || "")}"></div>
    </div>`;
}

async function createMemory() {
  const content = document.getElementById("newContent").value.trim();
  if (!content) { toast("Content is required", "error"); return; }
  const body = { content };
  const uid = document.getElementById("newUserId").value.trim();
  const aid = document.getElementById("newAgentId").value.trim();
  if (uid) body.user_id = uid;
  if (aid) body.agent_id = aid;
  try {
    await jfetch("/api/memories", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    toast("Created");
    state.page = 1;
    loadMemories();
  } catch (e) {
    toast("Create failed: " + e.message, "error");
  }
}

document.addEventListener("DOMContentLoaded", init);
```

- [ ] **Step 3: Write `src/memdeck/web/style.css`**

```css
:root {
  --bg: #f8f7f4;
  --fg: #1a1a2e;
  --muted: #6b7280;
  --accent: #8b5cf6;
  --accent-soft: rgba(139, 92, 246, 0.1);
  --border: rgba(0, 0, 0, 0.08);
  --card-bg: rgba(255, 255, 255, 0.7);
  --shadow-soft: 0 4px 24px rgba(0, 0, 0, 0.06);
  --shadow-glow: 0 8px 32px rgba(139, 92, 246, 0.15);
}

* { box-sizing: border-box; margin: 0; padding: 0; }

body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  background: var(--bg);
  color: var(--fg);
  min-height: 100vh;
  overflow: hidden;
  position: relative;
}

.orb { position: fixed; border-radius: 50%; filter: blur(80px); opacity: 0.4; pointer-events: none; z-index: 0; }
.orb-1 { width: 400px; height: 400px; background: #c4b5fd; top: -100px; left: -100px; }
.orb-2 { width: 500px; height: 500px; background: #fbcfe8; bottom: -150px; right: -100px; opacity: 0.3; }
.orb-3 { width: 300px; height: 300px; background: #fde68a; top: 40%; left: 50%; opacity: 0.25; }
.orb-4 { width: 250px; height: 250px; background: #a7f3d0; bottom: 20%; left: 10%; opacity: 0.3; }

.app { display: grid; grid-template-columns: 380px 1fr; height: 100vh; position: relative; z-index: 1; }

.sidebar {
  background: var(--card-bg);
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
  border-right: 1px solid var(--border);
  display: flex; flex-direction: column; overflow: hidden;
}
.sidebar-header { padding: 20px; border-bottom: 1px solid var(--border); }

.logo {
  font-size: 20px; font-weight: 700;
  background: linear-gradient(135deg, #8b5cf6, #ec4899);
  -webkit-background-clip: text; background-clip: text;
  -webkit-text-fill-color: transparent;
  margin-bottom: 4px; display: flex; align-items: center; gap: 8px;
}
.logo-dot {
  width: 10px; height: 10px; border-radius: 50%;
  background: linear-gradient(135deg, #8b5cf6, #ec4899);
  box-shadow: 0 0 12px rgba(139, 92, 246, 0.5);
  -webkit-text-fill-color: initial;
}
.subtitle { font-size: 12px; color: var(--muted); margin-bottom: 16px; }

.search-box { position: relative; margin-bottom: 12px; }
.search-box input {
  width: 100%; padding: 10px 14px 10px 36px;
  border: 1px solid var(--border); border-radius: 10px; font-size: 13px;
  background: rgba(255, 255, 255, 0.8); font-family: inherit; outline: none; transition: all 0.2s;
}
.search-box input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
.search-box input:disabled { opacity: 0.5; }
.search-icon { position: absolute; left: 12px; top: 50%; transform: translateY(-50%); color: var(--muted); font-size: 14px; }

.filter-row { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }
.filter-chip {
  padding: 5px 12px; border-radius: 20px; font-size: 12px; cursor: pointer;
  border: 1px solid var(--border); background: rgba(255, 255, 255, 0.6);
  transition: all 0.2s; user-select: none;
}
.filter-chip:hover { background: rgba(255, 255, 255, 0.9); }
.filter-chip.active { background: var(--accent); color: white; border-color: var(--accent); }

.stats { display: flex; gap: 12px; font-size: 11px; color: var(--muted); padding-top: 8px; border-top: 1px solid var(--border); }
.stat-item strong { color: var(--fg); font-size: 13px; }

.date-filter { margin-bottom: 12px; padding-top: 12px; border-top: 1px solid var(--border); }
.date-row { display: flex; align-items: flex-end; gap: 6px; margin-bottom: 8px; }
.date-item { flex: 1; }
.date-item label { display: block; font-size: 11px; color: var(--muted); margin-bottom: 4px; font-weight: 500; }
.date-item input[type="date"] {
  width: 100%; padding: 6px 8px; border: 1px solid var(--border); border-radius: 8px;
  font-size: 12px; font-family: inherit; background: rgba(255, 255, 255, 0.8);
  outline: none; color: var(--fg);
}
.date-item input[type="date"]:focus { border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }
.date-sep { color: var(--muted); font-size: 12px; padding-bottom: 6px; }
.date-clear {
  width: 24px; height: 24px; border-radius: 6px; border: 1px solid var(--border);
  background: rgba(255, 255, 255, 0.6); cursor: pointer; font-size: 11px;
  color: var(--muted); margin-bottom: 1px;
}
.date-clear:hover:not(:disabled) { background: #fef2f2; color: #ef4444; border-color: #ef4444; }
.date-clear:disabled { opacity: 0.3; cursor: not-allowed; }
.date-quick { display: flex; gap: 4px; }
.quick-btn {
  flex: 1; text-align: center; padding: 4px 8px; font-size: 11px; border-radius: 6px;
  cursor: pointer; background: rgba(255, 255, 255, 0.5); border: 1px solid var(--border);
  color: var(--muted); transition: all 0.2s; user-select: none;
}
.quick-btn:hover { background: white; color: var(--accent); border-color: var(--accent); }
.quick-btn.active { background: var(--accent); color: white; border-color: var(--accent); }

.memory-list { flex: 1; overflow-y: auto; padding: 12px; }
.memory-card {
  padding: 12px; border-radius: 12px; margin-bottom: 8px; cursor: pointer;
  transition: all 0.2s; background: rgba(255, 255, 255, 0.6);
  border: 1px solid transparent; position: relative; overflow: hidden;
}
.card-stripe { position: absolute; left: 0; top: 0; bottom: 0; width: 3px; }
.memory-card:hover { background: rgba(255, 255, 255, 0.9); transform: translateX(2px); box-shadow: var(--shadow-soft); }
.memory-card.active { background: white; border-color: var(--accent); box-shadow: var(--shadow-glow); }
.memory-card-title {
  font-size: 13px; font-weight: 600; line-height: 1.5;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; margin-bottom: 6px;
}
.memory-card-meta { display: flex; justify-content: space-between; align-items: center; font-size: 11px; color: var(--muted); }
.strategy-tag { padding: 2px 8px; border-radius: 10px; font-size: 10px; font-weight: 500; }

.pagination {
  padding: 12px 20px; border-top: 1px solid var(--border);
  display: flex; justify-content: space-between; align-items: center;
  font-size: 12px; color: var(--muted);
}
.pagination button {
  padding: 6px 14px; border: 1px solid var(--border); border-radius: 8px;
  background: white; cursor: pointer; font-size: 12px; font-family: inherit; transition: all 0.2s;
}
.pagination button:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
.pagination button:disabled { opacity: 0.4; cursor: not-allowed; }

.detail { display: flex; flex-direction: column; overflow: hidden; padding: 24px 32px; overflow-y: auto; }
.detail-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 24px; }
.detail-title-area { flex: 1; }
.detail-label { font-size: 12px; color: var(--muted); margin: 8px 0 4px; font-weight: 500; }
.detail-actions { display: flex; gap: 8px; }

.btn {
  padding: 8px 16px; border-radius: 10px; font-size: 13px; cursor: pointer;
  border: 1px solid var(--border); background: white; font-family: inherit;
  transition: all 0.2s; display: inline-flex; align-items: center; gap: 6px;
}
#newBtn { width: 100%; justify-content: center; margin-bottom: 12px; }
.btn:hover { border-color: var(--accent); color: var(--accent); }
.btn-primary {
  background: linear-gradient(135deg, #8b5cf6, #7c3aed); color: white;
  border-color: transparent; box-shadow: 0 4px 12px rgba(139, 92, 246, 0.3);
}
.btn-primary:hover { color: white; opacity: 0.9; transform: translateY(-1px); }
.btn-danger { color: #ef4444; border-color: rgba(239, 68, 68, 0.3); }
.btn-danger:hover { background: #fef2f2; border-color: #ef4444; color: #ef4444; }

.form-group { margin-bottom: 20px; }
.form-group label {
  display: block; font-size: 12px; font-weight: 600; color: var(--muted);
  margin-bottom: 6px; text-transform: uppercase; letter-spacing: 0.5px;
}
textarea, input[type="text"], input[type="password"], select {
  width: 100%; padding: 12px 14px; border: 1px solid var(--border); border-radius: 10px;
  font-size: 14px; font-family: inherit; background: rgba(255, 255, 255, 0.8);
  outline: none; transition: all 0.2s; line-height: 1.6; color: var(--fg);
}
textarea { resize: vertical; min-height: 200px; }
textarea.mono { font-family: ui-monospace, Menlo, monospace; font-size: 12px; min-height: 120px; }
textarea:focus, input:focus, select:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }

.meta-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 16px; margin-bottom: 20px; }
.meta-card { padding: 14px; background: rgba(255, 255, 255, 0.6); border: 1px solid var(--border); border-radius: 12px; }
.meta-card .meta-label { font-size: 11px; color: var(--muted); margin-bottom: 4px; }
.meta-card .meta-value { font-size: 13px; font-weight: 500; word-break: break-all; }

.empty-state { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; color: var(--muted); }
.empty-icon { font-size: 48px; margin-bottom: 16px; opacity: 0.5; }
.empty-text { font-size: 14px; }

.loading { text-align: center; padding: 40px; color: var(--muted); font-size: 13px; }
.loading.err { color: #ef4444; }
.spinner {
  display: inline-block; width: 20px; height: 20px;
  border: 2px solid var(--border); border-top-color: var(--accent);
  border-radius: 50%; animation: spin 0.8s linear infinite;
  margin-right: 8px; vertical-align: middle;
}
@keyframes spin { to { transform: rotate(360deg); } }

.toast {
  position: fixed; top: 20px; right: 20px; padding: 12px 20px; border-radius: 10px;
  background: white; box-shadow: 0 4px 20px rgba(0, 0, 0, 0.15); font-size: 13px;
  z-index: 1000; transform: translateX(120%); transition: transform 0.3s ease;
}
.toast.show { transform: translateX(0); }
.toast.success { border-left: 3px solid #10b981; }
.toast.error { border-left: 3px solid #ef4444; }

.setup {
  position: relative; z-index: 1; min-height: 100vh;
  display: flex; align-items: center; justify-content: center; padding: 24px;
}
.setup-card {
  width: 460px; max-width: 100%;
  background: var(--card-bg); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px);
  border: 1px solid var(--border); border-radius: 16px; padding: 32px;
  box-shadow: var(--shadow-soft);
}
.setup-actions { display: flex; gap: 8px; justify-content: flex-end; }
.setup-msg { margin-top: 12px; font-size: 13px; min-height: 18px; }
.setup-msg.ok { color: #10b981; }
.setup-msg.err { color: #ef4444; }
.hint { font-size: 11px; color: var(--muted); margin-top: 6px; }
.hint code { background: rgba(0, 0, 0, 0.05); padding: 1px 4px; border-radius: 4px; }

::-webkit-scrollbar { width: 6px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: rgba(0, 0, 0, 0.15); border-radius: 3px; }
::-webkit-scrollbar-thumb:hover { background: rgba(0, 0, 0, 0.25); }
```

- [ ] **Step 4: Run full test suite (server tests must still pass)**

```bash
.venv/bin/python -m pytest -v
```

Expected: all passed (frontend changes don't affect Python tests).

- [ ] **Step 5: Manual verification**

```bash
.venv/bin/memdeck --no-browser --port 8799
```

Then in a browser open `http://localhost:8799`:
1. With no `~/.memdeck/config.json`: setup wizard appears; entering a reachable mem0 host + key shows "Connection OK"; Save & Start lands in the main app; `~/.memdeck/config.json` exists with mode 600.
2. Main app: list loads, category chips derived from data, dates filter, search works, edit + save persists, delete removes, create adds.
3. Re-run with `--setup`: wizard returns, prefilled except the key.

- [ ] **Step 6: Commit**

```bash
git add src/memdeck/web
git commit -m "feat: English frontend with dynamic categories, XSS-safe rendering, setup wizard"
```

---

### Task 12: Documentation (README, backends guide, CONTRIBUTING)

**Files:**
- Modify: `README.md` (full rewrite)
- Create: `README.zh-CN.md`
- Create: `docs/backends.md`
- Create: `CONTRIBUTING.md`

**Interfaces:** none (docs only). Content requirements come from the spec §9.

- [ ] **Step 1: Rewrite `README.md`**

```markdown
# 🎮 MemDeck

Universal agent memory manager. Browse, search, edit, and manage AI agent memories
across multiple backends — from your own machine.

> English (canonical) | [简体中文](README.zh-CN.md)

## Features

- 📋 **Browse** — paginated list with category and date filters
- 🔍 **Search** — semantic search (when the backend supports it)
- ✏️ **Edit / Create / Delete** — full CRUD with metadata editing
- 🧩 **Backends** — mem0 today; capability-driven abstraction for more
- 🔒 **Local & private** — binds to 127.0.0.1, no telemetry, your API key never
  leaves your machine except to the backend you configure
- 🎨 **Liquid glass UI** — light theme, no build step

## Install & run

Requires Python 3.10+. Zero runtime dependencies.

​```bash
pipx install .        # or: pip install .
memdeck               # opens http://localhost:8765
​```

On first run MemDeck shows a setup wizard: pick a backend, enter the server URL
and API key, test the connection, save. The config lands in
`~/.memdeck/config.json` (mode 0600).

## Configuration

`~/.memdeck/config.json`:

​```json
{
  "backend": "mem0",
  "mem0": {
    "host": "https://your-mem0-instance.example.com",
    "api_key": "your-api-key",
    "user_id": "your-user-id",
    "agent_id": "your-agent-id"
  },
  "ui": { "category_key": "category" }
}
​```

Environment variables override the file — a complete env-only setup needs no file:

| Variable | Overrides |
|---|---|
| `MEMDECK_BACKEND` | `backend` |
| `MEMDECK_MEM0_HOST` | `mem0.host` |
| `MEMDECK_MEM0_API_KEY` | `mem0.api_key` |
| `MEMDECK_MEM0_USER_ID` | `mem0.user_id` |
| `MEMDECK_MEM0_AGENT_ID` | `mem0.agent_id` |
| `MEMDECK_CATEGORY_KEY` | `ui.category_key` |

Reconfigure any time with `memdeck --setup`. Category chips are derived from
`metadata[category_key]` — set it to `__strategy__` to manage memories written
by hermes-era agents.

## Security notes

- Binds to `127.0.0.1` by default (`--host` exposes it — know what you are doing).
- Rejects cross-origin mutations (Origin / `Sec-Fetch-Site` / `Content-Type`
  checks) and DNS-rebinding attempts (Host header allowlist).
- The setup API is only writable while unconfigured, so a malicious page cannot
  overwrite your configuration.
- The API key is stored in `~/.memdeck/config.json` (0600) or supplied via
  environment variables; it is never rendered in the UI or returned by any API.
- What MemDeck does **not** do: no telemetry, no logging of memory content,
  no third-party calls other than the backend you configure.

## Screenshots

TODO (add before wider announcement)

## Adding a backend

See [docs/backends.md](docs/backends.md).

## Development

​```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/ruff check src tests
​```

## License

MIT
```

(Replace the `​`` ` escapes with real triple backticks when writing the file.)

- [ ] **Step 2: Write `README.zh-CN.md`** — a faithful Chinese translation of the README above, headed by
`> [English（权威版本）](README.md) | 简体中文` and a note that the English version is
authoritative and the translation may lag.

- [ ] **Step 3: Write `docs/backends.md`**

```markdown
# Writing a MemDeck backend

A backend is a class implementing `memdeck.backends.base.MemoryBackend` plus one
registry entry. The in-memory reference implementation is
[`tests/fake_backend.py`](../tests/fake_backend.py) — start there.

## Contract

- Return `MemoryRecord` objects. Timestamps must be tz-aware (`datetime` with
  `tzinfo`); parse your backend's wire format yourself (see
  `Mem0Backend._parse_time` for the mem0 Z-suffix handling).
- Declare `capabilities()`. The query engine passes `MemoryFilters` to
  `list_memories` **only** when `server_side_filters` is true; otherwise it
  fetches pages and filters locally.
- Raise typed errors: `NotFoundError`, `AuthError`, `BackendError`. Never
  include credentials in error messages — they surface in the UI.

## Register

Add your class to `REGISTRY` in `src/memdeck/backends/__init__.py`:

​```python
REGISTRY: dict[str, type[MemoryBackend]] = {
    "mem0": Mem0Backend,
    "mybackend": MyBackend,
}
​```

If your backend needs constructor settings, follow the `build_backend` pattern
used for mem0 (a settings dataclass on `memdeck.config.Config`).

## Test

Point the adapter tests at a mock HTTP server (see
`tests/test_mem0_backend.py`) and exercise: pagination, time normalization,
error mapping, and each capability flag.
```

- [ ] **Step 4: Write `CONTRIBUTING.md`**

```markdown
# Contributing

Thanks for improving MemDeck!

## Setup

​```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
​```

## Before opening a PR

- `.venv/bin/pytest` passes
- `.venv/bin/ruff check src tests` and `.venv/bin/ruff format --check src tests` are clean
- New backend? Read [docs/backends.md](docs/backends.md) and include adapter
  tests against a mock server
- Keep runtime dependencies at zero (stdlib only)

## Translations

`README.zh-CN.md` is community-maintained; the English README is authoritative.
Translation PRs are welcome — mention which English commit they track.
```

- [ ] **Step 5: Commit**

```bash
git add README.md README.zh-CN.md docs/backends.md CONTRIBUTING.md
git commit -m "docs: rewrite README for open-source release, add backend guide"
```

---

### Task 13: CI, lint pass, remove legacy script, final acceptance

**Files:**
- Create: `.github/workflows/ci.yml`
- Delete: `mem0_manager.py`
- Modify: none else

**Interfaces:** none.

- [ ] **Step 1: Write `.github/workflows/ci.yml`**

```yaml
name: CI
on:
  push:
    branches: [main]
  pull_request:

jobs:
  test:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        python-version: ["3.10", "3.11", "3.12", "3.13"]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python-version }}
      - run: pip install -e ".[dev]"
      - run: ruff check src tests
      - run: ruff format --check src tests
      - run: pytest -v
```

- [ ] **Step 2: Format and lint everything**

```bash
.venv/bin/ruff format src tests
.venv/bin/ruff check src tests --fix
.venv/bin/python -m pytest -v
```

Expected: all tests pass after formatting.

- [ ] **Step 3: Remove the legacy script**

```bash
git rm mem0_manager.py
```

- [ ] **Step 4: Final acceptance checklist (manual)**

Run each and record results in the PR description (requires `pipx` on PATH):

```bash
pipx install .
memdeck --port 8801
```

1. Fresh machine feel: `mv ~/.memdeck/config.json ~/.memdeck/config.json.bak` (if present) → wizard appears, completes, config file 0600, no restart needed.
2. Legacy categories: set `category_key` to `__strategy__` in the wizard → hermes-era memories show strategy chips.
3. Filters: category filter shows correct page counts (spec acceptance #3).
4. Security: from any other origin (e.g. a `file://` page with `fetch("http://localhost:8801/api/memories", {method:"POST", ...})`) → 403.
5. `env | grep MEMDECK` — env-only config works: unset file, export `MEMDECK_MEM0_HOST/API_KEY`, app runs.
6. API key absent from every response (spot-check `/api/config`).
7. Push branch → CI matrix green on 3.10–3.13.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/ci.yml
git commit -m "ci: add ruff + pytest matrix for python 3.10-3.13"
git commit -m "chore: remove legacy single-file mem0_manager.py" mem0_manager.py
```

---

## Plan Self-Review Notes

- Spec coverage: abstraction (Tasks 3–6), capability engine + pagination fix (Task 5), config/wizard/atomic-0600/gating (Tasks 2, 9), security middleware (Task 8), English frontend + dynamic categories + XSS (Task 11), static serving (Task 10), tests/CI (Tasks 1–10, 13), docs (Task 12), legacy removal + acceptance (Task 13). Env-var-only config is covered by Task 2 tests + Task 13 manual step 5.
- Type consistency: `MemoryRecord.content` everywhere (mem0 `memory` mapped in adapter); envelope `results/total/page/page_size` in Task 7 matches `app.js` in Task 11; `AppState(backend_factory)` signature identical in Task 7 tests and implementation.
- Known deliberate deviations: `tests/test_cli.py` and `tests/test_fake_backend.py` are additive test files beyond the spec's indicative list; `/api/config` additionally returns `category_key` (non-secret, required by the frontend).
