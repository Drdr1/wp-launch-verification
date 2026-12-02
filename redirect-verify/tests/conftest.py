"""A tiny fake website whose answers each test decides."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest


def page(canonical: str | None, robots: str = "") -> str:
    tags = ""
    if canonical is not None:
        tags += f'<link rel="canonical" href="{canonical}">'
    if robots:
        tags += f'<meta name="robots" content="{robots}">'
    return f"<html><head>{tags}</head><body>ok</body></html>"


class FakeSite:
    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, str, str]] = {}  # path -> (status, location, body)
        self.ignore_query = True
        self.ignore_slash = True
        self.hits: list[str] = []

    def redirect(self, source: str, target: str, code: int = 301) -> None:
        self.routes[source] = (code, target, "")

    def gone(self, source: str, code: int = 410) -> None:
        self.routes[source] = (code, "", "")

    def ok(self, path: str, canonical: str | None = "", robots: str = "") -> None:
        self.routes[path] = (200, "", page(path if canonical == "" else canonical, robots))

    def lookup(self, raw: str) -> tuple[int, str, str]:
        parts = urlsplit(raw)
        forms = [raw] + ([parts.path] if self.ignore_query else [])
        candidates = []
        for form in forms:
            path, _, query = form.partition("?")
            tail = "?" + query if query else ""
            candidates.append(form)
            if self.ignore_slash:
                candidates += [(path.rstrip("/") or "/") + tail, (path if path.endswith("/") else path + "/") + tail]
        for c in candidates:
            if c in self.routes:
                return self.routes[c]
        return (404, "", "not found")


@pytest.fixture
def site():
    fake = FakeSite()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            fake.hits.append(self.path)
            status, location, body = fake.lookup(self.path)
            self.send_response(status)
            if location:
                self.send_header("Location", location)
            data = body.encode()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    fake.base = f"http://127.0.0.1:{server.server_address[1]}"
    yield fake
    server.shutdown()
