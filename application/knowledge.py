"""Use cases: index a tenant's site, hybrid retrieval.

Sections:

- indexing: Ingestion pipeline: discover -> fetch -> clean -> chunk -> embed (changed only) ->
  upsert.
- ingestion_service: Ingestion workflows behind the command line: prepare storage, crawl a tenant's
  site, index pages the operator already has. The ports below are implemented in infrastructure.
- retrieval: Hybrid retrieval use case: embed the query, then search the tenant's chunks.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Protocol

from domain.knowledge import (
    ChunkRepository,
    CleanDocument,
    Embedder,
    FetchedPage,
    HtmlCleaner,
    PageObserver,
    PageSource,
    RetrievedChunk,
    chunk_sections,
    content_hash,
    on_allowed_host,
)
from domain.tenancy import TenantManifest

# ---- indexing ----------------------------------------------------------------------------------
logger = logging.getLogger("ingestion.pipeline")


@dataclass
class IngestReport:
    discovered: int = 0
    fetched: int = 0
    documents_indexed: int = 0
    chunks_embedded: int = 0
    chunks_unchanged: int = 0
    documents_deleted: int = 0
    failures: list[str] = field(default_factory=list)


def embedding_text(doc: CleanDocument, section_path: str, text: str) -> str:
    """Title and heading path are prepended so short chunks keep their context."""
    header = doc.title if not section_path else f"{doc.title} — {section_path}"
    return f"{header}\n\n{text}"


class IngestionPipeline:
    def __init__(
        self,
        crawler: PageSource,
        store: ChunkRepository,
        embedder: Embedder,
        cleaner: HtmlCleaner,
        *,
        fetch_concurrency: int = 4,
        observers: Sequence[PageObserver] = (),
    ) -> None:
        if fetch_concurrency < 1:
            raise ValueError("fetch_concurrency must be at least 1")
        self._fetch_concurrency = fetch_concurrency
        self._crawler = crawler
        self._cleaner = cleaner
        self._store = store
        self._embedder = embedder
        self._observers = tuple(observers)

    async def index_document(
        self, tenant_id: str, doc: CleanDocument, report: IngestReport
    ) -> None:
        chunks = chunk_sections(doc.sections)
        if not chunks:
            return
        existing = await self._store.existing_hashes(tenant_id, doc.url)
        changed = [c for c in chunks if existing.get(c.index) != c.content_hash]
        vectors = (
            await self._embedder.embed(
                [embedding_text(doc, c.section_path, c.text) for c in changed]
            )
            if changed
            else []
        )
        by_index = {c.index: v for c, v in zip(changed, vectors, strict=True)}
        await self._store.upsert_document(
            tenant_id,
            url=doc.url,
            title=doc.title,
            language=doc.language,
            doc_hash=content_hash(doc.text),
            chunks=chunks,
            embeddings=[by_index.get(c.index) for c in chunks],
            embedding_model=self._embedder.model,
        )
        report.documents_indexed += 1
        report.chunks_embedded += len(changed)
        report.chunks_unchanged += len(chunks) - len(changed)

    async def _index_page(
        self, manifest: TenantManifest, page: FetchedPage, report: IngestReport
    ) -> str | None:
        """Clean and index one page; a failure is reported, never raised.

        Only pages on the tenant's own hosts are indexed: a page that redirected to another
        host is skipped, and a canonical link pointing to another host is ignored (the page
        keeps its own URL), so no other site's content is ever stored or cited as the tenant's.
        """
        hosts = manifest.allowed_hosts()
        if not on_allowed_host(page.url, hosts):
            logger.warning("page_off_site", extra={"url": page.url})
            report.failures.append(f"{page.url}: off-site")
            return None
        try:
            doc = self._cleaner(page.html, page.url, manifest.persona.languages[0])
            if not on_allowed_host(doc.url, hosts):
                logger.warning("canonical_off_site", extra={"url": page.url})
                doc = replace(doc, url=page.url)
            await self.index_document(manifest.tenant_id, doc, report)
            for observer in self._observers:
                await observer.page_indexed(manifest.tenant_id, doc.url, page.html)
            return doc.url
        except Exception as exc:  # one bad page must not stop the run
            logger.exception("index_failed", extra={"url": page.url})
            report.failures.append(f"{page.url}: {type(exc).__name__}")
            return None

    async def index_pages(
        self, manifest: TenantManifest, pages: Iterable[FetchedPage]
    ) -> IngestReport:
        """Index pages the caller already has (local HTML files); nothing is crawled or pruned."""
        report = IngestReport()
        for page in pages:
            report.fetched += 1
            await self._index_page(manifest, page, report)
        logger.info("ingest_complete", extra={"tenant": manifest.tenant_id, **report.__dict__})
        return report

    async def run(self, manifest: TenantManifest, *, prune: bool = True) -> IngestReport:
        report = IngestReport()
        cfg = manifest.skills.site_search
        if not cfg.enabled:
            return report
        hosts = manifest.allowed_hosts()
        urls: list[str] = []
        for source in cfg.sources:
            urls.extend(await self._crawler.discover(source, hosts))
        urls = list(dict.fromkeys(urls))
        report.discovered = len(urls)

        indexed_urls: list[str] = []
        # Pages are fetched ``fetch_concurrency`` at a time, then indexed one by one in URL
        # order (embedding is the bottleneck and the report stays deterministic). Batches
        # keep at most that many pages in memory.
        step = self._fetch_concurrency
        for start in range(0, len(urls), step):
            batch = urls[start : start + step]
            async with asyncio.TaskGroup() as tg:
                fetches = [tg.create_task(self._crawler.fetch(url)) for url in batch]
            for url, fetch in zip(batch, fetches, strict=True):
                page = fetch.result()
                if page is None:
                    report.failures.append(url)
                    continue
                report.fetched += 1
                indexed = await self._index_page(manifest, page, report)
                if indexed is not None:
                    indexed_urls.append(indexed)

        # Only prune when the crawl clearly succeeded, so an outage never wipes the index.
        if prune and urls and report.fetched >= 0.8 * len(urls):
            report.documents_deleted = await self._store.delete_documents_not_in(
                manifest.tenant_id, indexed_urls
            )
        logger.info("ingest_complete", extra={"tenant": manifest.tenant_id, **report.__dict__})
        return report


# ---- ingestion_service -------------------------------------------------------------------------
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


# ---- retrieval ---------------------------------------------------------------------------------
class HybridRetriever:
    """Embeds the query with the platform embedding model, then runs hybrid search.

    Reranking (cross-encoder) slots in here later; Phase 1 uses RRF ordering only.
    """

    def __init__(self, store: ChunkRepository, embedder: Embedder, *, candidates: int = 30) -> None:
        self._store = store
        self._embedder = embedder
        self._candidates = candidates

    async def search(self, tenant_id: str, query: str, *, top_k: int = 5) -> list[RetrievedChunk]:
        query = query.strip()
        if not query:
            return []
        [vector] = await self._embedder.embed([query])
        return await self._store.hybrid_search(
            tenant_id, query, vector, top_k=top_k, candidates=self._candidates
        )
