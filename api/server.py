"""HTTP server for the Hypixel SkyBlock Craft Flipper API (local & Render)."""

from __future__ import annotations

import os
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from api_router import handle_request

BASE_DIR = Path(__file__).parent
PID_FILE = BASE_DIR / "server.pid"
RUNTIME = "render" if os.environ.get("RENDER") else "local"
CORS_ORIGIN = os.environ.get("CORS_ORIGIN") or "*"


class DashboardHandler(BaseHTTPRequestHandler):
    """Serves API endpoints (with CORS) and local frontend files via api_router."""

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        print(f"[server] {self.address_string()} - {format % args}")

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", CORS_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _write_response(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Content-Length", "0")
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        status, ctype, body = handle_request("GET", parsed.path, parsed.query, runtime=RUNTIME)
        self._write_response(status, ctype, body)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        status, ctype, body = handle_request("POST", parsed.path, parsed.query, raw_body, runtime=RUNTIME)
        self._write_response(status, ctype, body)
        if RUNTIME == "local" and parsed.path == "/api/shutdown" and status == 200:
            threading.Thread(target=self.server.shutdown, daemon=True).start()


def run_server(host: str | None = None, port: int = 8765) -> None:
    bind_host = host or os.environ.get("HOST") or ("0.0.0.0" if RUNTIME == "render" else "127.0.0.1")
    server = ThreadingHTTPServer((bind_host, port), DashboardHandler)
    if RUNTIME == "local":
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    print(f"SkyBlock Craft Flipper API running at http://{bind_host}:{port} (runtime={RUNTIME}, PID={os.getpid()})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down API server...")
    finally:
        server.server_close()
        if PID_FILE.exists():
            try:
                if PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                    PID_FILE.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    port_env = int(os.environ.get("PORT", "8765"))
    run_server(port=port_env)
