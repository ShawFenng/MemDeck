# 🎮 MemDeck

Universal agent memory management tool. Browse, search, edit, and manage AI agent memories across multiple backends.

## Features

- 📋 **Browse** - List all memories with pagination and type-based filtering
- 🔍 **Search** - Semantic search across all memories
- 📅 **Date Filter** - Filter memories by date range with quick presets (today, 7 days, 30 days)
- ✏️ **Edit** - Modify memory content and metadata inline
- ➕ **Create** - Add new memories directly
- 🗑️ **Delete** - Remove memories with confirmation
- 🎨 **Liquid Glass UI** - Light theme with colorful orb backdrop

## Backends

| Backend | Status | Description |
|---------|--------|-------------|
| **mem0** | ✅ Active | mem0.ai platform / self-hosted mem0 server |
| **holographic** | 🔜 Planned | Holographic memory store |
| _more_ | 🔜 Planned | Extensible backend architecture |

## Quick Start

```bash
# Clone
git clone https://github.com/ShawFenng/MemDeck.git
cd MemDeck

# Run (no dependencies needed - pure Python stdlib)
python3 mem0_manager.py

# Opens http://localhost:8765
```

## Configuration

MemDeck reads connection config from `~/.hermes/mem0.json`:

```json
{
  "mode": "platform",
  "host": "https://your-mem0-instance.example.com",
  "api_key": "your-api-key",
  "user_id": "your-user-id",
  "agent_id": "hermes"
}
```

## Tech Stack

- **Backend**: Python 3.10+ (stdlib only, zero dependencies)
- **Frontend**: Single-file HTML/CSS/JS (no build step)
- **Timezone**: Auto-detect from system, correctly handles UTC timestamps from mem0 API

## License

MIT
