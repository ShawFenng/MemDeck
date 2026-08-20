# Contributing

Thanks for improving MemDeck!

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Before opening a PR

- `.venv/bin/pytest` passes
- `.venv/bin/ruff check src tests` and `.venv/bin/ruff format --check src tests` are clean
- New backend? Read [docs/backends.md](docs/backends.md) and include adapter
  tests against a mock server
- Keep runtime dependencies at zero (stdlib only)

## Translations

`README.zh-CN.md` is community-maintained; the English README is authoritative.
Translation PRs are welcome — mention which English commit they track.
