from __future__ import annotations

import hmac
import json
import threading
import urllib.parse
from collections.abc import Callable
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import ClassVar

from memdeck.backends import build_backend
from memdeck.backends.base import (
    AuthError,
    BackendError,
    MemoryBackend,
    MemoryFilters,
    NotFoundError,
    UnsupportedSearchError,
)
from memdeck.config import (
    Config,
    Mem0Settings,
    UISettings,
    api_key_overridden_by_env,
    is_complete,
    load_config,
    mode_too_open,
    save_config,
)
from memdeck.core import QueryEngine, record_to_json


class AppState:
    def __init__(
        self,
        config: Config,
        config_file: Path,
        backend_factory: Callable[[], MemoryBackend],
        force_setup: bool = False,
    ) -> None:
        self.config = config
        self.config_file = config_file
        self.backend_factory = backend_factory
        self.force_setup = force_setup
        self._backend: MemoryBackend | None = None

    @property
    def engine(self) -> QueryEngine:
        if self._backend is None:
            self._backend = self.backend_factory()
        return QueryEngine(self._backend)

    def configured(self) -> bool:
        return is_complete(self.config)

    def setup_allowed(self) -> bool:
        return self.force_setup or not self.configured()

    def reload_config(self) -> None:
        self.config = load_config(self.config_file)
        self.rebuild_backend()

    def rebuild_backend(self) -> None:
        self._backend = None


class MemDeckServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr, state: AppState) -> None:
        super().__init__(addr, Handler)
        self.app_state = state
        # Post-bind address: when addr uses port 0 the kernel assigns the real
        # port, so allowed_hosts must be derived from server_address.
        host, port = self.server_address[:2]
        names = {"localhost", "127.0.0.1", "[::1]", host}
        self.allowed_hosts = {f"{name}:{port}" for name in names}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    # -- helpers ----------------------------------------------------------

    @property
    def state(self) -> AppState:
        return self.server.app_state

    def _send_json(self, data, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, message: str, detail: str | None = None) -> None:
        payload: dict = {"message": message}
        if detail:
            payload["detail"] = detail
        self._send_json({"error": payload}, status)

    def _read_json_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            raise ValueError("invalid Content-Length header") from None
        # A bad UTF-8 body raises UnicodeDecodeError, a ValueError subclass, so
        # the callers' `except ValueError` covers it too.
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError("request body is not valid JSON") from None
        if not isinstance(body, dict):
            # ValueError (not TypeError) on purpose: the callers' except ValueError
            # maps this to the uniform 400 path; TypeError would escape it.
            raise ValueError("request body must be a JSON object")  # noqa: TRY004
        return body

    def _handle_backend_error(self, e: BackendError) -> None:
        if isinstance(e, NotFoundError):
            self._error(404, e.message, e.detail)
        elif isinstance(e, AuthError):
            self._error(502, e.message, "Check the API key in setup")
        elif isinstance(e, UnsupportedSearchError):
            self._error(501, e.message, e.detail)
        else:
            self._error(502, e.message, e.detail)

    # -- security ----------------------------------------------------------

    def _host_allowed(self) -> bool:
        host = self.headers.get("Host", "")
        return host in self.server.allowed_hosts

    def _mutation_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is not None:
            port = self.server.server_address[1]
            allowed_origins = {
                f"http://localhost:{port}",
                f"http://127.0.0.1:{port}",
                f"http://[::1]:{port}",
            }
            if origin not in allowed_origins:
                return False
        site = self.headers.get("Sec-Fetch-Site")
        if site is not None and site not in ("same-origin", "none"):
            return False
        content_type = self.headers.get("Content-Type", "")
        return content_type.split(";")[0].strip().lower() == "application/json"

    # -- routing ----------------------------------------------------------

    STATIC_FILES: ClassVar[dict] = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/index.html": ("index.html", "text/html; charset=utf-8"),
        "/app.js": ("app.js", "application/javascript; charset=utf-8"),
        "/style.css": ("style.css", "text/css; charset=utf-8"),
    }

    def do_GET(self):
        if not self._host_allowed():
            self._error(403, "host header not allowed")
            return
        parsed = urllib.parse.urlparse(self.path)
        params = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
        path = parsed.path
        try:
            if not path.startswith("/api/"):
                self._send_static(path)
                return
            if path == "/api/config":
                self._send_config()
            elif path == "/api/memories":
                self._list_memories(params)
            elif path.startswith("/api/memories/"):
                mem_id = path[len("/api/memories/") :]
                self._send_json(record_to_json(self.state.engine.get(mem_id)))
            elif path == "/api/search":
                self._search(params)
            elif path == "/api/setup/status":
                self._send_setup_status()
            elif path == "/api/settings":
                self._send_settings_status()
            else:
                self._error(404, "not found")
        except BackendError as e:
            self._handle_backend_error(e)

    def do_POST(self):
        if not self._host_allowed():
            self._error(403, "host header not allowed")
            return
        if not self._mutation_allowed():
            self._error(403, "mutation request not allowed")
            return
        try:
            body = self._read_json_body()
        except ValueError as e:
            self._error(400, str(e) or "invalid request body")
            return
        try:
            if self.path == "/api/memories":
                records = self.state.engine.create(
                    content=body.get("content", ""),
                    user_id=body.get("user_id"),
                    agent_id=body.get("agent_id"),
                    metadata=body.get("metadata"),
                )
                self._send_json({"results": [record_to_json(r) for r in records]})
            elif self.path == "/api/setup/test":
                self._setup_complete(body, save=False)
            elif self.path == "/api/setup/complete":
                self._setup_complete(body, save=True)
            elif self.path == "/api/settings/api_key":
                self._update_api_key(body)
            else:
                self._error(404, "not found")
        except BackendError as e:
            self._handle_backend_error(e)

    def do_PUT(self):
        if not self._host_allowed():
            self._error(403, "host header not allowed")
            return
        if not self._mutation_allowed():
            self._error(403, "mutation request not allowed")
            return
        try:
            body = self._read_json_body()
        except ValueError as e:
            self._error(400, str(e) or "invalid request body")
            return
        try:
            if self.path.startswith("/api/memories/"):
                mem_id = self.path[len("/api/memories/") :]
                record = self.state.engine.update(
                    mem_id, content=body.get("content", ""), metadata=body.get("metadata") or {}
                )
                self._send_json(record_to_json(record))
            else:
                self._error(404, "not found")
        except BackendError as e:
            self._handle_backend_error(e)

    def do_DELETE(self):
        if not self._host_allowed():
            self._error(403, "host header not allowed")
            return
        if not self._mutation_allowed():
            self._error(403, "mutation request not allowed")
            return
        try:
            if self.path.startswith("/api/memories/"):
                mem_id = self.path[len("/api/memories/") :]
                self.state.engine.delete(mem_id)
                self._send_json({"ok": True})
            else:
                self._error(404, "not found")
        except BackendError as e:
            self._handle_backend_error(e)

    # -- static assets -----------------------------------------------------

    def _send_static(self, path: str) -> None:
        entry = self.STATIC_FILES.get(path)
        if entry is None:
            self._error(404, "not found")
            return
        name, content_type = entry
        body = (
            resources.files("memdeck")
            .joinpath("web", name)
            .read_text(encoding="utf-8")
            .encode("utf-8")
        )
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # -- endpoint bodies ----------------------------------------------------

    def _send_config(self):
        # Report the backend actually in use (its ClassVar `name`), not the
        # config string: capabilities below come from the same live instance.
        backend = self.state.engine.backend
        caps = backend.capabilities()
        cfg = self.state.config
        self._send_json(
            {
                "backend": backend.name,
                "capabilities": {
                    "server_side_filters": caps.server_side_filters,
                    "semantic_search": caps.semantic_search,
                    "create": caps.create,
                    "update": caps.update,
                    "delete": caps.delete,
                },
                "user_id": cfg.mem0.user_id or self._observed_user_id(),
                "agent_id": cfg.mem0.agent_id or None,
                "host": cfg.mem0.host or None,
                "category_key": cfg.ui.category_key,
            }
        )

    def _observed_user_id(self) -> str | None:
        """Default user for the UI when the config pins none: the user of the
        first memory, so a single-user instance opens pre-scoped. A backend
        failure here must not break /api/config — degrade to None instead."""
        try:
            items = self.state.engine.list(page=1, page_size=1).items
        except BackendError:
            return None
        return items[0].user_id if items else None

    def _send_setup_status(self):
        state = self.state
        cfg = state.config
        self._send_json(
            {
                "needed": not state.configured(),
                "backends": ["mem0"],
                "prefilled": {
                    "host": cfg.mem0.host,
                    "user_id": cfg.mem0.user_id,
                    "agent_id": cfg.mem0.agent_id,
                    "category_key": cfg.ui.category_key,
                },
            }
        )

    def _setup_complete(self, body: dict, save: bool) -> None:
        if not self.state.setup_allowed():
            self._error(403, "setup is not available while a configuration exists")
            return
        candidate = Config(
            backend=body.get("backend", "mem0"),
            mem0=Mem0Settings(
                host=body.get("host", ""),
                api_key=body.get("api_key", ""),
                user_id=body.get("user_id", ""),
                agent_id=body.get("agent_id", ""),
            ),
            ui=UISettings(category_key=body.get("category_key", "category")),
        )
        if not is_complete(candidate):
            self._error(400, "backend, host, and api_key are required")
            return
        try:
            probe = build_backend(candidate)
            # Some hosted mem0 variants reject listing without an identifier
            probe.list_memories(page=1, page_size=1, user_id=candidate.mem0.user_id or None)
        except BackendError as e:
            self._error(400, e.message, e.detail)
            return
        if save:
            save_config(candidate, self.state.config_file)
            self.state.config = candidate
            self.state.rebuild_backend()
            self._send_json({"ok": True})
        else:
            self._send_json({"ok": True})

    def _send_settings_status(self):
        cfg = self.state.config
        self._send_json(
            {
                "configured": self.state.configured(),
                "api_key_set": bool(cfg.mem0.api_key),
                "api_key_source": "env" if api_key_overridden_by_env() else "config",
                "host": cfg.mem0.host or None,
            }
        )

    def _update_api_key(self, body: dict) -> None:
        if not self.state.configured():
            self._error(403, "no configuration to update; complete setup first")
            return
        if api_key_overridden_by_env():
            self._error(
                409,
                "the API key is pinned by the MEMDECK_MEM0_API_KEY environment variable",
                "Unset the variable and restart memdeck to manage the key here",
            )
            return
        current = body.get("current_api_key") or ""
        new_key = body.get("new_api_key") or ""
        if not new_key:
            self._error(400, "new_api_key is required")
            return
        if not hmac.compare_digest(
            current.encode("utf-8"), self.state.config.mem0.api_key.encode("utf-8")
        ):
            self._error(403, "current API key does not match")
            return
        # Base the candidate on the on-disk config so environment-derived values
        # of other fields do not get baked into the file.
        candidate = load_config(self.state.config_file, apply_env=False)
        candidate.mem0.api_key = new_key
        try:
            probe = build_backend(candidate)
            # Same identifier forwarding rule as the setup wizard probe.
            probe.list_memories(page=1, page_size=1, user_id=candidate.mem0.user_id or None)
        except BackendError as e:
            self._error(400, e.message, e.detail)
            return
        save_config(candidate, self.state.config_file)
        self.state.config = load_config(self.state.config_file)
        self.state.rebuild_backend()
        self._send_json({"ok": True})

    def _list_memories(self, params):
        try:
            page = max(1, int(params.get("page", 1)))
            page_size = max(1, min(200, int(params.get("page_size", 50))))
        except ValueError:
            self._error(400, "page and page_size must be integers")
            return
        try:
            filters = MemoryFilters(
                category=params.get("category"),
                category_key=self.state.config.ui.category_key,
                date_from=date.fromisoformat(params["date_from"])
                if "date_from" in params
                else None,
                date_to=date.fromisoformat(params["date_to"]) if "date_to" in params else None,
            )
        except ValueError:
            self._error(400, "invalid date filter; expected YYYY-MM-DD")
            return
        result = self.state.engine.list(
            page=page,
            page_size=page_size,
            user_id=params.get("user_id") or self.state.config.mem0.user_id or None,
            filters=filters,
        )
        self._send_json(
            {
                "results": [record_to_json(r) for r in result.items],
                "total": result.total,
                "page": page,
                "page_size": page_size,
            }
        )

    def _search(self, params):
        query = params.get("q", "")
        records = self.state.engine.search(
            query=query,
            user_id=params.get("user_id") or self.state.config.mem0.user_id or None,
        )
        self._send_json({"results": [record_to_json(r) for r in records]})


def run_server(
    host: str,
    port: int,
    config_path: str | None,
    open_browser: bool = True,
    force_setup: bool = False,
) -> None:
    from memdeck.config import default_path

    path = Path(config_path) if config_path else None
    config = load_config(path)
    file = path if path is not None else default_path()
    if file.exists() and mode_too_open(file):
        print(f"warning: {file} permissions are looser than 0600; tighten with: chmod 600 {file}")

    def factory() -> MemoryBackend:
        return build_backend(load_config(path))

    state = AppState(
        config=config, config_file=file, backend_factory=factory, force_setup=force_setup
    )
    server = MemDeckServer((host, port), state)
    print(f"memdeck listening on http://{host}:{port}")
    if open_browser:
        import webbrowser

        def _open():
            import time

            time.sleep(0.5)
            webbrowser.open(f"http://{'localhost' if host == '127.0.0.1' else host}:{port}")

        threading.Thread(target=_open, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
