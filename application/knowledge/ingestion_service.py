"""Ingestion workflows behind the command line: prepare storage, crawl a tenant's site,
index pages the operator already has. The ports below are implemented in infrastructure.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from application.knowledge.indexing import IngestionPipeline, IngestReport
from domain.knowledge.documents import FetchedPage
from domain.tenancy.manifest import TenantManifest


class ManifestSource(Protocol):
    def load(self, path: Path) -> TenantManifest: ...


class SchemaInstaller(Protocol):
    async def install(self) -> None:
        """Create tables, indexes and row-level security policies."""
        ...


# Opens a pipeline wired to real adapters and releases them on exit.
PipelineProvider = Callable[[], AbstractAsyncContextManager[IngestionPipeline]]


@dataclass(frozen=True)
class LocalPage:
    """An HTML page read from disk; ``name`` becomes the last URL path segment."""

    name: str
    html: str


class IngestionService:
    def __init__(
        self, manifests: ManifestSource, schema: SchemaInstaller, pipelines: PipelineProvider
    ) -> None:
        self._manifests, self._schema, self._pipelines = manifests, schema, pipelines

    async def init_storage(self) -> None:
        await self._schema.install()

    async def crawl(self, manifest_path: Path, *, prune: bool = True) -> IngestReport:
        """Crawl and index the tenant's configured sources; prune pages no longer found."""
        manifest = self._manifests.load(manifest_path)
        async with self._pipelines() as pipeline:
            return await pipeline.run(manifest, prune=prune)

    async def index_local_pages(
        self, manifest_path: Path, pages: Sequence[LocalPage], base_url: str
    ) -> IngestReport:
        """Index pages served at ``base_url``; nothing is crawled or pruned."""
        manifest = self._manifests.load(manifest_path)
        prefix = base_url.rstrip("/") + "/"
        fetched = [FetchedPage(url=prefix + page.name, html=page.html) for page in pages]
        async with self._pipelines() as pipeline:
            return await pipeline.index_pages(manifest, fetched)
