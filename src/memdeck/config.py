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
class PgVectorSettings:
    """Direct-PostgreSQL access to a self-hosted OpenMemory vector store."""

    dsn: str = ""
    ollama_host: str = "http://localhost:11434"
    embed_model: str = "nomic-embed-text"


@dataclass
class UISettings:
    category_key: str = "category"


@dataclass
class Config:
    backend: str = "mem0"
    mem0: Mem0Settings = field(default_factory=Mem0Settings)
    pgvector: PgVectorSettings = field(default_factory=PgVectorSettings)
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
        for key, value in raw.get("pgvector", {}).items():
            if hasattr(cfg.pgvector, key):
                setattr(cfg.pgvector, key, value)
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
    if env("MEMDECK_PG_DSN"):
        cfg.pgvector.dsn = env("MEMDECK_PG_DSN")
    if env("MEMDECK_OLLAMA_HOST"):
        cfg.pgvector.ollama_host = env("MEMDECK_OLLAMA_HOST")
    if env("MEMDECK_CATEGORY_KEY"):
        cfg.ui.category_key = env("MEMDECK_CATEGORY_KEY")
    return cfg


def is_complete(cfg: Config) -> bool:
    if not (cfg.backend and cfg.mem0.host and cfg.mem0.api_key):
        return False
    # openmemory-pg reads via the DSN but still writes via the REST API,
    # so both the DSN and the REST credentials are required.
    if cfg.backend == "openmemory-pg":
        return bool(cfg.pgvector.dsn)
    return True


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
