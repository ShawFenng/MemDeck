"""openmemory-pg backend: pure-logic unit tests plus opt-in live integration.

The unit tests cover payload mapping, SQL clause building, config wiring and
error paths without a database. The integration tests run only when
MEMDECK_PG_DSN points at a live OpenMemory PostgreSQL store (the self-hosted
docker stack); otherwise they skip.
"""

import os
from datetime import date, datetime, timezone

import pytest

from memdeck.backends import build_backend
from memdeck.backends.base import BackendError, MemoryFilters
from memdeck.backends.pgvector import filter_clauses, row_to_record
from memdeck.config import Config, Mem0Settings, PgVectorSettings, is_complete, load_config

DSN = os.environ.get("MEMDECK_PG_DSN", "")
USER_ID = os.environ.get("MEMDECK_PG_USER_ID", "fenngs_mem_base")

# -- row_to_record -------------------------------------------------------


def test_row_to_record_maps_reserved_keys_to_fields():
    payload = {
        "data": "likes tea",
        "hash": "h1",
        "user_id": "u1",
        "agent_id": "a1",
        "run_id": "r1",
        "created_at": "2026-08-27T02:22:36.430475+00:00",
        "updated_at": "2026-08-27T02:22:36.430475+00:00",
        "channel": "desktop",
        "text_lemmatized": "likes tea",
    }
    rec = row_to_record("id-1", payload)
    assert rec.id == "id-1"
    assert rec.content == "likes tea"
    assert rec.user_id == "u1"
    assert rec.agent_id == "a1"
    assert rec.hash == "h1"
    assert rec.created_at is not None and rec.created_at.tzinfo is not None
    # Non-reserved payload keys land in metadata, mirroring the server's
    # _serialize_memory: channel/text_lemmatized are metadata, data is not.
    assert rec.metadata == {"channel": "desktop", "text_lemmatized": "likes tea"}


def test_row_to_record_tolerates_missing_payload_keys():
    rec = row_to_record(42, {})
    assert rec.id == "42"
    assert rec.content == ""
    assert rec.metadata == {}
    assert rec.created_at is None


# -- filter_clauses ------------------------------------------------------


def test_filter_clauses_empty():
    clauses, params = filter_clauses(None, None)
    assert clauses == []
    assert params == []


def test_filter_clauses_user_and_category():
    filters = MemoryFilters(category="preference", category_key="__strategy__")
    clauses, params = filter_clauses(filters, "u1")
    assert clauses == ["payload->>'user_id' = %s", "payload->>%s = %s"]
    assert params == ["u1", "__strategy__", "preference"]


def test_filter_clauses_dates_use_utc_bounds():
    tz = timezone.utc
    filters = MemoryFilters(date_from=date(2026, 8, 1), date_to=date(2026, 8, 31))
    clauses, params = filter_clauses(filters, None, local_tz=tz)
    assert clauses == [
        "payload->>'created_at' >= %s",
        "payload->>'created_at' <= %s",
    ]
    assert params[0].startswith("2026-08-01T00:00:00")
    assert params[1].startswith("2026-08-31T23:59:59")


# -- construction / config wiring -----------------------------------------


def _pg_config(**pg) -> Config:
    return Config(
        backend="openmemory-pg",
        mem0=Mem0Settings(host="http://localhost:8888", api_key="k", user_id="u1"),
        pgvector=PgVectorSettings(**pg),
    )


def test_missing_dsn_is_rejected():
    with pytest.raises(BackendError, match="DSN"):
        build_backend(_pg_config())


def test_is_complete_requires_dsn_for_pg_backend():
    assert not is_complete(_pg_config())
    assert is_complete(_pg_config(dsn="postgresql://localhost/postgres"))
    # Other backends don't need the DSN.
    cfg = _pg_config()
    cfg.backend = "openmemory"
    assert is_complete(cfg)


def test_build_backend_returns_pgvector_instance():
    from memdeck.backends.pgvector import PgVectorBackend

    backend = build_backend(_pg_config(dsn="postgresql://localhost/postgres"))
    assert isinstance(backend, PgVectorBackend)
    caps = backend.capabilities()
    assert caps.server_side_filters and caps.semantic_search
    assert caps.create and caps.update and caps.delete


def test_load_config_reads_pgvector_section_and_env(tmp_path, monkeypatch):
    f = tmp_path / "config.json"
    f.write_text(
        '{"backend": "openmemory-pg", "mem0": {"host": "http://h", "api_key": "k"},'
        ' "pgvector": {"dsn": "postgresql://from-file/postgres"}}'
    )
    monkeypatch.setenv("MEMDECK_OLLAMA_HOST", "http://ollama:11434")
    cfg = load_config(f)
    assert cfg.pgvector.dsn == "postgresql://from-file/postgres"
    assert cfg.pgvector.ollama_host == "http://ollama:11434"
    assert cfg.pgvector.embed_model == "nomic-embed-text"
    monkeypatch.setenv("MEMDECK_PG_DSN", "postgresql://from-env/postgres")
    assert load_config(f).pgvector.dsn == "postgresql://from-env/postgres"


def test_load_config_tolerates_files_without_pgvector_section(tmp_path):
    f = tmp_path / "config.json"
    f.write_text('{"backend": "mem0", "mem0": {"host": "http://h", "api_key": "k"}}')
    cfg = load_config(f)
    assert cfg.pgvector.dsn == ""


# -- live integration (opt-in) ---------------------------------------------


@pytest.mark.skipif(not DSN, reason="MEMDECK_PG_DSN not set")
def test_live_list_pagination_and_get():
    backend = build_backend(_pg_config(dsn=DSN))
    page1 = backend.list_memories(page=1, page_size=5, user_id=USER_ID)
    assert page1.total > 0
    assert len(page1.items) == 5
    # Ordering: newest first.
    times = [r.created_at for r in page1.items if r.created_at]
    assert times == sorted(times, reverse=True)
    page2 = backend.list_memories(page=2, page_size=5, user_id=USER_ID)
    ids1 = {r.id for r in page1.items}
    ids2 = {r.id for r in page2.items}
    assert not (ids1 & ids2)
    got = backend.get_memory(page1.items[0].id)
    assert got.content == page1.items[0].content


@pytest.mark.skipif(not DSN, reason="MEMDECK_PG_DSN not set")
def test_live_server_side_filters():
    backend = build_backend(_pg_config(dsn=DSN))
    unfiltered = backend.list_memories(page=1, page_size=1, user_id=USER_ID)
    latest = unfiltered.items[0].created_at or datetime.now(timezone.utc)
    # Date filters are local-day bounds converted to UTC; compare results in
    # the same local timezone rather than raw UTC dates (which may cross days).
    local_tz = datetime.now().astimezone().tzinfo
    local_day = latest.astimezone(local_tz).date()
    filters = MemoryFilters(date_from=local_day, date_to=local_day)
    day = backend.list_memories(page=1, page_size=50, user_id=USER_ID, filters=filters)
    assert 0 < day.total <= unfiltered.total
    assert all(
        r.created_at is None or r.created_at.astimezone(local_tz).date() == local_day
        for r in day.items
    )


@pytest.mark.skipif(not DSN, reason="MEMDECK_PG_DSN not set")
def test_live_semantic_search_with_ollama():
    backend = build_backend(_pg_config(dsn=DSN))
    results = backend.search_memories(query="网络与代理工具", user_id=USER_ID, limit=5)
    assert 0 < len(results) <= 5
    assert all(r.content for r in results)
