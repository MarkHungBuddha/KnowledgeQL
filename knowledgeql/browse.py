"""Local read-only web preview.

One Python process serves the static page and a small JSON API backed by the fixed
queries in catalog.py. It listens on 127.0.0.1 only, accepts GET and HEAD, checks the
Host header against DNS rebinding, and requires a per-launch session token that the
terminal prints. There is no endpoint for SQL, file paths or raw logs.
"""

from contextlib import contextmanager, suppress
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import tempfile
from urllib.parse import parse_qs, urlsplit

from . import upgrade
from .embedding import LocalE5
from .service import KnowledgeQL
from .write import create_preview_database

WEB = Path(__file__).with_name("web")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
DENIED_CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
DENIED = """<!doctype html><html lang="zh-Hant-TW"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>需要從終端機開啟 · KnowledgeQL</title>
<style>body{font:16px/1.7 system-ui,sans-serif;max-width:34rem;margin:15vh auto;padding:0 1.5rem;color:#2b2a27}h1{font-size:1.25rem}</style>
<body>
<h1>請用終端機顯示的網址開啟</h1>
<p>本機服務每次啟動都會產生新的存取碼。請回到執行 <code>knowledgeql browse</code>
的終端機，複製含 <code>token=</code> 的完整網址，再貼到瀏覽器。</p>
</body></html>"""
INT = re.compile(r"[0-9]{1,18}")


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status


def _int(value: str | None, name: str, *, required=True) -> int | None:
    if value is None or value == "":
        if required:
            raise ApiError(HTTPStatus.BAD_REQUEST, f"Missing {name}")
        return None
    if not INT.fullmatch(value):
        raise ApiError(HTTPStatus.BAD_REQUEST, f"Expected a numeric {name}")
    return int(value)


def _one(params: dict, name: str, default: str | None = None) -> str | None:
    values = params.get(name)
    if not values:
        return default
    if len(values) != 1:
        raise ApiError(HTTPStatus.BAD_REQUEST, f"Repeated parameter {name}")
    return values[0]


def _found(result: dict) -> dict:
    if not result.get("found", True):
        raise ApiError(HTTPStatus.NOT_FOUND, "Not found")
    return result


def route(service: KnowledgeQL, path: str, params: dict, source: dict) -> dict:
    """Map one GET path to a fixed catalog call. Unknown paths raise ApiError(404)."""
    parts = path.strip("/").split("/")
    if parts[0] != "api":
        raise ApiError(HTTPStatus.NOT_FOUND, "Not found")
    match parts[1:]:
        case ["overview"]:
            return service.overview() | {"source": source}
        case ["themes"]:
            return service.list_themes()
        case ["themes", key]:
            return _found(service.get_theme(_int(key, "theme ID")))
        case ["search"]:
            mode = _one(params, "mode", "keyword")
            if mode not in ("keyword", "semantic"):
                raise ValueError("Unknown search mode")
            return service.search_memories(
                _one(params, "q", ""),
                _int(_one(params, "theme"), "theme", required=False),
                _one(params, "type", "ANY"),
                _one(params, "status", "CURRENT"),
                _int(_one(params, "limit", "100"), "limit"),
                semantic=mode == "semantic",
            )
        case ["memories", key]:
            return _found(service.get_memory(_int(key, "memory ID")))
        case ["memories", key, "history"]:
            return _found(service.get_history(_int(key, "memory ID")))
        case ["memories", key, "excerpt"]:
            return _found(service.get_excerpt(_int(key, "memory ID")))
        case ["changes"]:
            return service.recent_changes(_int(_one(params, "limit", "60"), "limit"))
    raise ApiError(HTTPStatus.NOT_FOUND, "Not found")


class PreviewServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, service: KnowledgeQL, port: int, source: dict):
        self.source = source
        self.service = service
        self.token = secrets.token_urlsafe(24)
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def port(self) -> int:
        return self.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?token={self.token}"


class Handler(BaseHTTPRequestHandler):
    server: PreviewServer
    server_version = "KnowledgeQL"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # Keep the terminal free of request logs.
        pass

    def _send(self, status, body: bytes, content_type: str, extra=(), csp=CSP):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", csp)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, status, message):
        if self.path.startswith("/api/"):
            self._json(status, {"error": message})
        else:
            self._send(status, message.encode("utf-8"), "text/plain; charset=utf-8")

    def _denied(self):
        self._send(HTTPStatus.FORBIDDEN, DENIED.encode(), "text/html; charset=utf-8", csp=DENIED_CSP)

    @property
    def _cookie(self) -> str:
        # Browsers share cookies across ports, so each preview names its own.
        return f"kql_session_{self.server.port}"

    def _host_ok(self) -> bool:
        port = self.server.port
        return self.headers.get("Host", "") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _session_ok(self) -> bool:
        cookie = SimpleCookie()
        with suppress(Exception):
            cookie.load(self.headers.get("Cookie", ""))
        morsel = cookie.get(self._cookie)
        return morsel is not None and secrets.compare_digest(morsel.value, self.server.token)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._host_ok():
            return self._error(HTTPStatus.MISDIRECTED_REQUEST, "Unexpected Host header")
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in {"same-origin", "none"}:
            return self._error(HTTPStatus.FORBIDDEN, "Cross-site request refused")
        url = urlsplit(self.path)
        params = parse_qs(url.query, keep_blank_values=True, max_num_fields=20)
        token = params.get("token", [None])[0]
        if url.path == "/" and token is not None:
            if not secrets.compare_digest(token, self.server.token):
                return self._denied()
            cookie = f"{self._cookie}={self.server.token}; Path=/; HttpOnly; SameSite=Strict"
            return self._send(HTTPStatus.SEE_OTHER, b"", "text/plain; charset=utf-8",
                              [("Location", "/"), ("Set-Cookie", cookie)])
        if not self._session_ok():
            if url.path.startswith("/api/"):
                return self._json(HTTPStatus.UNAUTHORIZED, {"error": "Session required"})
            return self._denied()
        if url.path in ASSETS:
            name, content_type = ASSETS[url.path]
            return self._send(HTTPStatus.OK, (WEB / name).read_bytes(), content_type)
        if not url.path.startswith("/api/"):
            return self._error(HTTPStatus.NOT_FOUND, "Not found")
        try:
            return self._json(HTTPStatus.OK, route(self.server.service, url.path, params,
                                                   self.server.source))
        except ApiError as exc:
            return self._json(exc.status, {"error": str(exc)})
        except ValueError as exc:
            return self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except sqlite3.Error:
            return self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Database error"})

    def _refuse(self):
        self._error(HTTPStatus.METHOD_NOT_ALLOWED, "Read-only preview")

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _refuse


def missing_assets() -> list[str]:
    return [name for name, _ in ASSETS.values() if not (WEB / name).is_file()]


@contextmanager
def open_browser_server(path: Path | None, model: Path | None, port: int):
    """Only CLI arguments select the database and optional local encoder."""
    if path is None:
        with DemoPreview(port) as demo:
            yield demo.server
        return

    info = upgrade.check(path)
    if info["format"] not in {"v0.1", "v0.2"} or info["problems"]:
        raise ValueError("Unsupported or damaged KnowledgeQL database")
    encoder = None
    if (model is not None and info["dimensions"] == LocalE5.dimensions
            and info["counts"]["vectors"]):
        with suppress(Exception):  # Missing optional dependencies or unusable model files.
            encoder = LocalE5(model)
    source = {"demo": False, "name": path.name, "format": info["format"],
              "retention": info.get("retention", "full"), "semantic": encoder is not None,
              "fallback": model is not None and encoder is None}
    with PreviewServer(KnowledgeQL(path, encoder), port, source) as server:
        yield server


class DemoPreview:
    """Create a fresh synthetic database in a temporary folder and serve it."""

    def __init__(self, port: int = 0):
        missing = missing_assets()
        if missing:
            raise ValueError("Missing web assets: " + ", ".join(missing))
        self.folder = Path(tempfile.mkdtemp(prefix="knowledgeql-demo-"))
        try:
            path = self.folder / "demo.db"
            create_preview_database(path)
            self.server = PreviewServer(KnowledgeQL(path), port, {"demo": True, "semantic": False})
        except BaseException:
            shutil.rmtree(self.folder, ignore_errors=True)
            raise

    def close(self):
        self.server.server_close()
        shutil.rmtree(self.folder, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
