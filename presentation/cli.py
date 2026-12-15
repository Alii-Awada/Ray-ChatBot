"""Ingestion command line: ``python -m ingestion {init-db,crawl,index-html}``.

Collects input (arguments, local HTML files), calls the ``IngestionService`` use cases and
prints the report. The service is wired by the composition root.

Command-line interfaces.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from application.knowledge import IngestionService, IngestReport, LocalPage


# ---- ingestion ---------------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ingestion")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db", help="create tables, indexes and RLS policies (owner DSN)")
    crawl = sub.add_parser("crawl", help="crawl and index a tenant's configured sources")
    crawl.add_argument("manifest", type=Path)
    crawl.add_argument("--no-prune", action="store_true")
    local = sub.add_parser("index-html", help="index local HTML files (offline demo/testing)")
    local.add_argument("manifest", type=Path)
    local.add_argument("files", nargs="+", type=Path)
    local.add_argument("--base-url", required=True, help="URL prefix the files are served at")
    return parser


def run_cli(argv: list[str] | None, service: IngestionService) -> int:
    args = build_parser().parse_args(argv)

    if args.cmd == "init-db":
        asyncio.run(service.init_storage())
        print("schema applied")
        return 0

    report: IngestReport
    if args.cmd == "crawl":
        report = asyncio.run(service.crawl(args.manifest, prune=not args.no_prune))
    else:
        pages = [LocalPage(name=path.stem, html=path.read_text("utf-8")) for path in args.files]
        report = asyncio.run(service.index_local_pages(args.manifest, pages, args.base_url))
    print(json.dumps(report.__dict__, indent=2))
    return 0 if not report.failures else 1
