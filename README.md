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

**Prerequisites:** Python 3.10+ (3.10–3.13 tested). Zero runtime dependencies —
MemDeck is pure standard library.

**Install with [pipx](https://pipx.pypa.io) (recommended)** — isolated
environment, `memdeck` on your PATH:

```bash
# Straight from this repository, no clone needed
pipx install git+https://github.com/ShawFenng/MemDeck

# Or from a local clone (useful when hacking on it)
git clone https://github.com/ShawFenng/MemDeck && cd MemDeck
pipx install .
```

**Alternatives:**

```bash
# uv users
uv tool install git+https://github.com/ShawFenng/MemDeck

# Plain pip (installs into the matching environment)
pip install git+https://github.com/ShawFenng/MemDeck
```

Upgrade later with `pipx upgrade memdeck` (or `uv tool upgrade memdeck`).

**Run:**

```bash
memdeck               # opens http://localhost:8765
```

On first run MemDeck shows a setup wizard: pick a backend, enter the server URL
and API key, test the connection, save. The config lands in
`~/.memdeck/config.json` (mode 0600). No wizard on the path? A complete
environment-variable setup works without any config file — see below.

## Configuration

`~/.memdeck/config.json`:

```json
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
```

Environment variables override the file — a complete env-only setup needs no file:

| Variable | Overrides |
|---|---|
| `MEMDECK_BACKEND` | `backend` |
| `MEMDECK_MEM0_HOST` | `mem0.host` |
| `MEMDECK_MEM0_API_KEY` | `mem0.api_key` |
| `MEMDECK_MEM0_USER_ID` | `mem0.user_id` |
| `MEMDECK_MEM0_AGENT_ID` | `mem0.agent_id` |
| `MEMDECK_CATEGORY_KEY` | `ui.category_key` |

Need to rotate your API key? Use the in-app Settings panel (the ⚙ button in the
sidebar): confirm the current key, enter the new one, and MemDeck validates the
new key against the backend before saving — no restart needed. `memdeck --setup`
still re-runs the full wizard, and direct edits to `~/.memdeck/config.json` take
effect on the next start. While `MEMDECK_MEM0_API_KEY` is set, the panel defers
to the environment. Category chips are derived from `metadata[category_key]` —
set it to `__strategy__` to manage memories written by hermes-era agents.

## Security notes

- Binds to `127.0.0.1` by default (`--host` exposes it — know what you are doing).
- Rejects cross-origin mutations (Origin / `Sec-Fetch-Site` / `Content-Type`
  checks) and DNS-rebinding attempts (Host header allowlist).
- The setup API is only writable while unconfigured, so a malicious page cannot
  overwrite your configuration.
- Changing the API key in Settings requires the current key (constant-time
  compared), and the new key is probe-verified against the backend before
  anything is saved.
- The API key is stored in `~/.memdeck/config.json` (0600) or supplied via
  environment variables; it is never rendered in the UI or returned by any API.
- What MemDeck does **not** do: no telemetry, no logging of memory content,
  no third-party calls other than the backend you configure.

## Screenshots

First-run setup wizard — connect your memory backend, test, and go:

![Setup wizard](docs/screenshots/wizard.png)

The main UI — category chips and colors are discovered from your data, not
hardcoded:

![Main UI](docs/screenshots/main.png)

(Screenshots show demo data against a mock backend.)

## Adding a backend

See [docs/backends.md](docs/backends.md).

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/ruff check src tests
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT
