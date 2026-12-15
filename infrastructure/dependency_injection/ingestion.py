"""Dependency injection for the ingestion CLI: binds ``IngestionService``'s ports to Postgres,
Ollama, the HTTP crawler and the YAML manifest loader.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from application.commerce.product_indexing import ProductIndexer
from application.knowledge.indexing import IngestionPipeline
from application.knowledge.ingestion_service import IngestionService
from infrastructure.commerce.pg_catalog import PgProductCatalog
from infrastructure.commerce.product_markup import extract_products
from infrastructure.configuration.settings import IngestSettings
from infrastructure.dependency_injection.common import (
    build_database,
    build_embedder,
    build_ollama,
)
from infrastructure.knowledge.crawler import Crawler
from infrastructure.knowledge.html_cleaner import clean_html
from infrastructure.knowledge.pg_chunk_store import ChunkStore
from infrastructure.shared.database import PgSchemaInstaller
from infrastructure.tenancy.manifest_loader import YamlManifestSource


def build_ingestion_service(settings: IngestSettings) -> IngestionService:
    @asynccontextmanager
    async def pipelines() -> AsyncIterator[IngestionPipeline]:
        db = build_database(settings, settings.database_url)
        await db.connect()
        ollama = build_ollama(settings)  # embeddings only: no chat options
        crawler = Crawler(
            concurrency=settings.crawl_concurrency, max_pages=settings.crawl_max_pages
        )
        try:
            yield IngestionPipeline(
                crawler,
                ChunkStore(db),
                build_embedder(settings, ollama),
                clean_html,
                fetch_concurrency=settings.crawl_concurrency,
                # Products on indexed pages feed the catalog suggest_items searches.
                observers=[ProductIndexer(extract_products, PgProductCatalog(db))],
            )
        finally:
            await crawler.aclose()
            await ollama.aclose()
            await db.close()

    schema = PgSchemaInstaller(
        settings.database_owner_url,
        settings.embedding_dim,
        settings.db_app_role,
    )
    return IngestionService(YamlManifestSource(), schema, pipelines)
