from __future__ import annotations

import http.client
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
MAX_REDIRECTS = 5
REDIRECT_CODES = (301, 302, 303, 307, 308)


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
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }
        # urllib auto-follows redirects only for GET/HEAD; hosted mem0 gateways
        # 307 non-GET calls (e.g. trailing-slash enforcement) which would
        # otherwise surface as "mem0 HTTP 307", so follow them here.
        for _ in range(MAX_REDIRECTS + 1):
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                    return json.loads(resp.read().decode() or "{}")
            except urllib.error.HTTPError as e:
                if e.code in REDIRECT_CODES and e.headers.get("Location"):
                    next_url = urllib.parse.urljoin(url, e.headers["Location"])
                    if urllib.parse.urlsplit(next_url).netloc != urllib.parse.urlsplit(url).netloc:
                        # Never forward the bearer token to a different host.
                        headers = {k: v for k, v in headers.items() if k != "Authorization"}
                    if e.code in (303, 301, 302):
                        method, data = "GET", None
                    url = next_url
                    continue
                raw = e.read().decode()
                # Error bodies (real or mock) may be any non-JSON text: degrade to a
                # text payload instead of letting a parse failure crash the error path.
                try:
                    payload = json.loads(raw)
                except Exception:  # noqa: BLE001
                    payload = {"error": raw}
                if e.code in (401, 403):
                    raise AuthError("mem0 rejected the credentials", detail=str(payload)) from e
                if e.code == 404:
                    raise NotFoundError(f"memory not found: {path}") from e
                raise BackendError(f"mem0 HTTP {e.code}", detail=str(payload)) from e
            except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
                # HTTPError (subclass of URLError) is handled above; this also maps
                # read-phase failures urllib does not wrap (RemoteDisconnected,
                # IncompleteRead, timeouts, resets) and scheme-less URLs (ValueError).
                raise BackendError(f"cannot reach mem0 server: {e}") from e
        raise BackendError(f"mem0 redirect loop exceeded {MAX_REDIRECTS} hops")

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

    def list_memories(
        self, *, page=1, page_size=50, user_id=None, filters: MemoryFilters | None = None
    ) -> Page:
        payload = self._api(
            "GET",
            "/v1/memories/",
            params={"page": page, "page_size": page_size, "user_id": user_id},
        )
        items = [self._to_record(m) for m in payload.get("results", [])]
        return Page(items=items, total=payload.get("total", len(items)))

    def get_memory(self, mem_id: str) -> MemoryRecord:
        return self._to_record(self._api("GET", f"/v1/memories/{mem_id}"))

    def create_memory(
        self, *, content, user_id=None, agent_id=None, metadata=None
    ) -> list[MemoryRecord]:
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
            self._api(
                "PUT", f"/v1/memories/{mem_id}", body={"memory": content, "metadata": metadata}
            )
        )

    def delete_memory(self, mem_id: str) -> None:
        self._api("DELETE", f"/v1/memories/{mem_id}")

    def search_memories(self, *, query: str, user_id=None, limit=50) -> list[MemoryRecord]:
        payload = self._api(
            "GET",
            "/v1/memories/search/",
            params={"query": query, "page_size": limit, "user_id": user_id},
        )
        return [self._to_record(m) for m in payload.get("results", [])]
