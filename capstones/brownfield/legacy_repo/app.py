#!/usr/bin/env python3
"""A tiny legacy HTTP service (stdlib-only).

This is intentionally plain: the brownfield capstone does not rewrite it.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: str) -> None:
        b = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/" or self.path == "/health":
            self._send(200, "ok\n")
            return
        self._send(404, "not found\n")


def main() -> int:
    host = "127.0.0.1"
    port = 8080
    httpd = HTTPServer((host, port), Handler)
    print(f"legacy service listening on http://{host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
