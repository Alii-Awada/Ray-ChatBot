"""Presentation tests for the ingestion command line, on the real ``IngestionService`` with
in-memory ports (no database, crawler or LLM)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from application.knowledge.indexing import IngestReport
from application.knowledge.ingestion_service import IngestionService
from domain.tenancy.manifest import TenantManifest
from presentation.cli.ingestion import run_cli
from tests.support.factories import make_manifest

MANIFEST = make_manifest("acme-store")


class FakePipeline:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    async def run(self, manifest: TenantManifest, *, prune: bool = True) -> IngestReport:
        self.calls.append(("run", (manifest.tenant_id, prune)))
        return IngestReport(fetched=2)

    async def index_pages(self, manifest: TenantManifest, pages: list[Any]) -> IngestReport:
        self.calls.append(("index_pages", [(p.url, p.html) for p in pages]))
        return IngestReport(fetched=len(pages))


class Ports:
    def __init__(self) -> None:
        self.pipeline = FakePipeline()
        self.loaded: list[Path] = []
        self.installed = 0

    def load(self, path: Path) -> TenantManifest:
        self.loaded.append(path)
        return MANIFEST

    async def install(self) -> None:
        self.installed += 1

    @asynccontextmanager
    async def pipelines(self) -> AsyncIterator[Any]:
        yield self.pipeline

    def service(self) -> IngestionService:
        return IngestionService(self, self, self.pipelines)


def test_init_db_installs_the_schema(capsys: pytest.CaptureFixture[str]) -> None:
    ports = Ports()
    assert run_cli(["init-db"], ports.service()) == 0
    assert ports.installed == 1
    assert "schema applied" in capsys.readouterr().out


def test_crawl_passes_the_prune_flag(capsys: pytest.CaptureFixture[str]) -> None:
    ports = Ports()
    assert run_cli(["crawl", "tenants/acme.yaml", "--no-prune"], ports.service()) == 0
    assert ports.loaded == [Path("tenants/acme.yaml")]
    assert ports.pipeline.calls == [("run", ("acme-store", False))]
    assert json.loads(capsys.readouterr().out)["fetched"] == 2


def test_index_html_serves_files_under_the_base_url(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = tmp_path / "returns.html"
    page.write_text("<h1>Returns</h1>", encoding="utf-8")
    ports = Ports()
    argv = ["index-html", "m.yaml", str(page), "--base-url", "https://shop.example/help/"]
    assert run_cli(argv, ports.service()) == 0
    assert ports.pipeline.calls == [
        ("index_pages", [("https://shop.example/help/returns", "<h1>Returns</h1>")])
    ]
    assert ports.loaded == [Path("m.yaml")]
    assert json.loads(capsys.readouterr().out)["fetched"] == 1


def test_unknown_command_is_rejected() -> None:
    with pytest.raises(SystemExit):
        run_cli(["reindex"], Ports().service())
