from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, ClassVar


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
