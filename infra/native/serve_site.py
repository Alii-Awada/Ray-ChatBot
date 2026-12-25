"""Serve the demo website the way apps/demo-site/nginx.conf does, without Docker.

  /          -> the built, prerendered demo website (apps/demo-site/dist)
  /widget/*  -> the built widget (apps/widget/dist)
  /menu      -> menu.html (extensionless pages, like nginx's try_files $uri.html)
  /v1/*      -> the chat API (--api), streamed, so the demo runs on one port like in Docker

Used by ``chatbot.ps1 native``. Local use only: it binds to 127.0.0.1.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

# Hop-by-hop headers are never forwarded.
_HOP = {
    "connection",
    "keep-alive",
    "proxy-connection",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


class DemoSiteHandler(SimpleHTTPRequestHandler):
    site_root: Path
    widget_root: Path
    api: str = "http://127.0.0.1:8000"

    def _is_api(self) -> bool:
        return urlsplit(self.path).path.startswith("/v1/")

    def _proxy(self) -> None:
        """Forward the request to the chat API and stream the answer back (SSE included)."""
        target = urlsplit(self.api)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() not in _HOP}
        if not self.headers.get("Origin"):  # same-origin GETs carry none (as in nginx.conf)
            proto = self.headers.get("X-Forwarded-Proto") or "http"
            host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host", "")
            headers["Origin"] = f"{proto}://{host}"
        conn = http.client.HTTPConnection(
            target.hostname or "127.0.0.1", target.port or 80, timeout=300
        )
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            resp = conn.getresponse()
        except OSError:
            conn.close()
            self.send_error(502, "chat API not reachable")
            return
        self.close_connection = True  # the end of the body is the end of the connection
        self.send_response(resp.status, resp.reason)
        for name, value in resp.getheaders():
            if name.lower() not in _HOP:
                self.send_header(name, value)
        super().end_headers()
        try:
            while chunk := resp.read1(8192):
                self.wfile.write(chunk)
                self.wfile.flush()
        except OSError:
            pass  # the visitor left mid-answer
        finally:
            conn.close()

    def do_GET(self) -> None:
        if self._is_api():
            self._proxy()
        else:
            super().do_GET()

    def do_HEAD(self) -> None:
        if self._is_api():
            self._proxy()
        else:
            super().do_HEAD()

    def do_POST(self) -> None:
        if self._is_api():
            self._proxy()
        else:
            self.send_error(405)

    def do_DELETE(self) -> None:
        if self._is_api():
            self._proxy()
        else:
            self.send_error(405)

    def do_OPTIONS(self) -> None:
        if self._is_api():
            self._proxy()
        else:
            self.send_error(405)

    def translate_path(self, path: str) -> str:
        rel = unquote(urlsplit(path).path)
        if rel.startswith("/widget/"):
            base, rel = self.widget_root, rel[len("/widget/") :]
        else:
            base, rel = self.site_root, rel.lstrip("/")
        target = (base / rel).resolve()
        if not target.is_relative_to(base):  # "../" escapes
            return str(base / "__not_found__")
        if not target.exists() and target.suffix == "":
            html = target.with_suffix(".html")
            if html.is_file():
                return str(html)
        return str(target)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        pass  # keep the shared console for the API's logs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, required=True, help="built demo site folder")
    parser.add_argument("--widget", type=Path, required=True, help="built widget folder")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="chat API for /v1/")
    args = parser.parse_args()
    DemoSiteHandler.api = args.api
    DemoSiteHandler.site_root = args.site.resolve()
    DemoSiteHandler.widget_root = args.widget.resolve()
    with ThreadingHTTPServer(("127.0.0.1", args.port), DemoSiteHandler) as httpd:
        print(f"demo site on http://localhost:{args.port}", flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            httpd.serve_forever()


if __name__ == "__main__":
    main()
