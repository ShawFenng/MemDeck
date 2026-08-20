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
    "Page",
    "UnsupportedSearchError",
    "build_backend",
]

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
