"""Serve the demo website the way apps/demo-site/nginx.conf does, without Docker.

  /          -> the built, prerendered demo website (apps/demo-site/dist)
  /widget/*  -> the built widget (apps/widget/dist)
  /menu      -> menu.html (extensionless pages, like nginx's try_files $uri.html)

Used by ``chatbot.ps1 native``. Local use only: it binds to 127.0.0.1.
"""

from __future__ import annotations

import argparse
import contextlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit


class DemoSiteHandler(SimpleHTTPRequestHandler):
    site_root: Path
    widget_root: Path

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
    args = parser.parse_args()
    DemoSiteHandler.site_root = args.site.resolve()
    DemoSiteHandler.widget_root = args.widget.resolve()
    with ThreadingHTTPServer(("127.0.0.1", args.port), DemoSiteHandler) as httpd:
        print(f"demo site on http://localhost:{args.port}", flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            httpd.serve_forever()


if __name__ == "__main__":
    main()
