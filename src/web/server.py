"""stdlib HTTP server for the local UI.

Loopback only, on purpose: this server opens a real browser and spends API
credit, so it must not be reachable off-machine.
"""

import json
import queue
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..pipeline import article_summaries
from ..ticker import InvalidTicker, normalize_ticker
from .jobs import REGISTRY, JobBusy

BIND_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
INDEX_PATH = Path(__file__).parent / "index.html"
INDEX_HTML = INDEX_PATH.read_text()

MAX_BODY_BYTES = 4096

# Article titles and rationale are scraped from third-party pages. Escaping
# these three characters as \u sequences keeps the payload inert even if a
# response is ever interpreted as markup; JSON decodes them back identically.
_HTML_UNSAFE = {"<": "\\u003c", ">": "\\u003e", "&": "\\u0026"}


def dump_json(payload) -> str:
    text = json.dumps(payload)
    for char, escaped in _HTML_UNSAFE.items():
        text = text.replace(char, escaped)
    return text
EVENT_TIMEOUT_S = 600


class Handler(BaseHTTPRequestHandler):
    server_version = "SeekingAlphaVerdict/1.0"
    protocol_version = "HTTP/1.1"

    # --- plumbing ---------------------------------------------------------

    def log_message(self, fmt, *args):  # quieter than the stdlib default
        pass

    def _send(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # This page renders scraped third-party text; keep it from reaching out.
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; "
                         "script-src 'unsafe-inline'; connect-src 'self'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict):
        self._send(status, dump_json(payload).encode(), "application/json; charset=utf-8")

    def _error(self, status: int, message: str):
        self._json(status, {"error": message})

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY_BYTES:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode())
        except (ValueError, UnicodeDecodeError):
            return {}

    def _ticker_or_400(self, raw: str) -> str | None:
        """Validate at the request boundary.

        storage re-validates too, but a raw request value should never get that
        far — defence in depth, and it produces a readable 400 instead of a 500.
        """
        try:
            return normalize_ticker(raw)
        except InvalidTicker as exc:
            self._error(400, str(exc))
            return None

    # --- routes -----------------------------------------------------------

    def do_GET(self):
        path = self.path.split("?", 1)[0]

        if path == "/":
            self._send(200, INDEX_HTML.encode(), "text/html; charset=utf-8")
            return

        if path.startswith("/api/articles/"):
            from urllib.parse import unquote
            symbol = self._ticker_or_400(unquote(path[len("/api/articles/"):]))
            if symbol is None:
                return
            self._json(200, {"ticker": symbol, "articles": article_summaries(symbol)})
            return

        if path.startswith("/api/events/"):
            self._stream_events(path[len("/api/events/"):])
            return

        self._error(404, f"No route for {path}")

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/api/analyze":
            self._error(404, f"No route for {path}")
            return

        payload = self._read_json()
        symbol = self._ticker_or_400(payload.get("ticker") or "")
        if symbol is None:
            return

        try:
            job = REGISTRY.start(symbol, force=bool(payload.get("force")))
        except JobBusy as exc:
            self._error(409, str(exc))
            return

        self._json(200, {"job_id": job.id, "ticker": symbol})

    # --- server-sent events ----------------------------------------------

    def _stream_events(self, job_id: str):
        job = REGISTRY.get(job_id)
        if job is None:
            self._error(404, "Unknown job. Start a new run.")
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        while True:
            try:
                event = job.events.get(timeout=EVENT_TIMEOUT_S)
            except queue.Empty:
                event = {"phase": "error", "kind": "Timeout",
                         "message": "The run stopped reporting. Check the terminal."}

            try:
                self.wfile.write(f"data: {dump_json(event)}\n\n".encode())
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return  # the page navigated away

            if event.get("phase") in ("done", "error") and job.finished.is_set():
                return
            if event.get("phase") == "done":
                return

    def do_HEAD(self):
        self._error(404, "No route")


def make_server(port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    """Bind a threading server on loopback. Never 0.0.0.0."""
    ThreadingHTTPServer.allow_reuse_address = True
    return ThreadingHTTPServer((BIND_HOST, port), Handler)
