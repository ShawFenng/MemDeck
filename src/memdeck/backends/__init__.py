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
from memdeck.backends.mem0 import Mem0Backend
from memdeck.backends.openmemory import OpenMemoryBackend
from memdeck.backends.pgvector import PgVectorBackend

__all__ = [
    "REGISTRY",
    "AuthError",
    "BackendCapabilities",
    "BackendError",
    "Mem0Backend",
    "MemoryBackend",
    "MemoryFilters",
    "MemoryRecord",
    "NotFoundError",
    "OpenMemoryBackend",
    "Page",
    "PgVectorBackend",
    "UnsupportedSearchError",
    "build_backend",
]

REGISTRY: dict[str, type[MemoryBackend]] = {
    "mem0": Mem0Backend,
    "openmemory": OpenMemoryBackend,
    "openmemory-pg": PgVectorBackend,
}


def build_backend(cfg) -> MemoryBackend:
    try:
        cls = REGISTRY[cfg.backend]
    except KeyError:
        raise BackendError(f"unknown backend: {cfg.backend!r}") from None
    if cls in (Mem0Backend, OpenMemoryBackend):
        return cls(cfg.mem0)
    if cls is PgVectorBackend:
        return PgVectorBackend(cfg.pgvector, cfg.mem0)
    return cls()
