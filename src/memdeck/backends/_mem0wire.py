"""Shared wire layer for the two mem0 REST dialects.

The hosted (/v1, Bearer) and self-hosted OpenMemory dialects exchange the
same memory-document model and differ only in paths, auth header, pagination
and search verb. This module owns what they share: timestamp parsing,
document -> MemoryRecord conversion, and HTTP transport with redirect
following and typed error mapping.

Trust model: MemDeck is a local, single-user client. Request URLs come from
the user's own configuration, and pointing the tool at loopback or private
hosts (a self-hosted OpenMemory instance) is a supported use case — so no
private-address blocklist is applied. What IS enforced: only http(s) URLs are
fetched (initial and every redirect hop), and credentials are never
forwarded across hosts on redirect.
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from memdeck.backends.base import AuthError, BackendError, MemoryRecord, NotFoundError

TIMEOUT = 30
MAX_REDIRECTS = 5
REDIRECT_CODES = (301, 302, 303, 307, 308)
ALLOWED_SCHEMES = {"http", "https"}
# Auth headers must never be forwarded to a different host on redirect.
SENSITIVE_HEADERS = {"authorization", "x-api-key"}


def parse_mem0_time(ts: str | None) -> datetime | None:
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


def to_record(d: dict) -> MemoryRecord:
    return MemoryRecord(
        id=str(d["id"]),
        content=d.get("memory", ""),
        metadata=d.get("metadata") or {},
        created_at=parse_mem0_time(d.get("created_at")),
        updated_at=parse_mem0_time(d.get("updated_at")),
        user_id=d.get("user_id"),
        agent_id=d.get("agent_id"),
        hash=d.get("hash"),
    )


def _require_http_url(url: str, name: str) -> None:
    scheme = urllib.parse.urlsplit(url).scheme
    if scheme not in ALLOWED_SCHEMES:
        # urllib would happily open file:// (and read the local file); never
        # fetch anything the backend dialect cannot legitimately speak.
        raise BackendError(f"{name} URL must be http(s), got {scheme!r}: {url}")


def http_json(
    method: str,
    url: str,
    *,
    headers: dict | None = None,
    body=None,
    params=None,
    name: str = "mem0",
) -> dict:
    """One JSON API call: follows redirects (urllib only does GET/HEAD) and
    maps HTTP/transport failures to typed BackendError subclasses. `name`
    labels error messages with the dialect ("mem0" / "openmemory")."""
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    data = json.dumps(body).encode() if body is not None else None
    headers = dict(headers or {})
    headers.setdefault("Content-Type", "application/json")
    for _ in range(MAX_REDIRECTS + 1):
        _require_http_url(url, name)
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            if e.code in REDIRECT_CODES and e.headers.get("Location"):
                next_url = urllib.parse.urljoin(url, e.headers["Location"])
                if urllib.parse.urlsplit(next_url).netloc != urllib.parse.urlsplit(url).netloc:
                    # Never forward credentials to a different host.
                    headers = {
                        k: v for k, v in headers.items() if k.lower() not in SENSITIVE_HEADERS
                    }
                if e.code in (301, 302, 303):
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
                raise AuthError(f"{name} rejected the credentials", detail=str(payload)) from e
            if e.code == 404:
                raise NotFoundError(f"memory not found: {url.rsplit('?', 1)[0]}") from e
            raise BackendError(f"{name} HTTP {e.code}", detail=str(payload)) from e
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
            # HTTPError (subclass of URLError) is handled above; this also maps
            # read-phase failures urllib does not wrap (RemoteDisconnected,
            # IncompleteRead, timeouts, resets) and scheme-less URLs (ValueError).
            raise BackendError(f"cannot reach {name} server: {e}") from e
    raise BackendError(f"{name} redirect loop exceeded {MAX_REDIRECTS} hops")
