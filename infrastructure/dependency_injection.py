"""Dependency injection: binds the application and domain ports to their adapters.

The composition roots in ``services/`` call these builders; nothing else names adapters.

Sections:

- common: Adapters both containers build the same way, from the settings both processes share.
- chat_api: Dependency injection for the chat API: builds every long-lived dependency once per
  process and binds the ports to their adapters.
- ingestion: Dependency injection for the ingestion CLI: binds ``IngestionService``'s ports to
  Postgres, Ollama, the HTTP crawler and the YAML manifest loader.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from application.commerce import ProductIndexer
from application.conversation import (
    ChatbotCatalog,
    ChatCompletionService,
    ConversationDeps,
    Orchestrator,
    StartSession,
)
from application.knowledge import HybridRetriever, IngestionPipeline, IngestionService
from application.llm import LLMGateway, Route
from application.shared import CheckReadiness, RateLimiter
from application.skills import SkillRegistry
from application.tenancy import AuthenticateSession, TenantRegistry, ThrottleRequests
from domain.conversation import ChatbotConfiguration
from domain.tenancy import SessionTokenService
from infrastructure.commerce import PgProductCatalog, extract_products
from infrastructure.configuration import CommonSettings, IngestSettings, Settings
from infrastructure.conversation import (
    LoggingEventPublisher,
    PgTokenUsageService,
    PgUnitOfWorkFactory,
)
from infrastructure.knowledge import ChunkStore, Crawler, clean_html
from infrastructure.llm import OllamaClient, OllamaEmbedder
from infrastructure.shared import Database, InMemoryRateLimiter, PgSchemaInstaller
from infrastructure.skills import (
    HandoffSkill,
    PageNavigatorSkill,
    SiteSearchSkill,
    SuggestItemsSkill,
    ViewOrderSkill,
)
from infrastructure.tenancy import SessionIssuer, YamlManifestSource, load_manifest_dir


# ---- common ------------------------------------------------------------------------------------
def build_database(settings: CommonSettings, dsn: str | None) -> Database:
    """The app-role pool (not connected yet). RLS applies: the role must not be a superuser."""
    if not dsn:
        raise ValueError("DATABASE_URL (the app-role DSN) is not set")
    return Database(dsn, max_size=settings.db_pool_max)


def build_ollama(settings: CommonSettings, *, think: bool | None = None) -> OllamaClient:
    return OllamaClient(
        settings.ollama_base_url,
        timeout_s=settings.ollama_timeout_s,
        keep_alive=settings.ollama_keep_alive,
        think=think,
    )


def build_embedder(settings: CommonSettings, ollama: OllamaClient) -> OllamaEmbedder:
    return OllamaEmbedder(ollama, settings.ollama_embed_model)


# ---- chat_api ----------------------------------------------------------------------------------
# ``AppServices`` satisfies the presentation layer's ``HttpServices`` protocol, which exposes
# only use cases and ports; ``chat_api_services`` builds it and releases it on shutdown.


@dataclass
class AppServices:
    settings: Settings
    tenants: TenantRegistry
    sessions: SessionTokenService
    limiter: RateLimiter
    conversation_deps: ConversationDeps
    db: Database | None = None
    ollama: OllamaClient | None = None
    readiness: CheckReadiness = field(init=False)
    start_session: StartSession = field(init=False)
    authenticate: AuthenticateSession = field(init=False)
    throttle: ThrottleRequests = field(init=False)

    def __post_init__(self) -> None:
        # Use cases over the ports above, so tests that inject fakes get them too.
        s = self.settings
        self.throttle = ThrottleRequests(
            self.tenants,
            self.limiter,
            trusted_proxy_hops=s.trusted_proxy_hops if s.trust_proxy_headers else 0,
        )
        self.start_session = StartSession(
            self.conversation_deps, self.tenants, self.sessions, self.throttle
        )
        self.authenticate = AuthenticateSession(self.tenants, self.sessions)
        db, ollama = self.db, self.ollama
        self.readiness = CheckReadiness(
            {
                "db": db.ping if db is not None else _down,
                "llm": ollama.health if ollama is not None else _down,
            }
        )

    async def aclose(self) -> None:
        if self.ollama is not None:
            await self.ollama.aclose()
        if self.db is not None:
            await self.db.close()


async def _down() -> bool:
    return False


def build_gateway(settings: Settings, ollama: OllamaClient) -> LLMGateway:
    def routes(model: str | None) -> list[Route]:
        primary = model or settings.ollama_chat_model
        out = [Route(ollama, primary)]
        if settings.ollama_fallback_model and settings.ollama_fallback_model != primary:
            out.append(Route(ollama, settings.ollama_fallback_model))
        return out

    return LLMGateway(
        {
            "small": routes(settings.ollama_chat_model_small),
            "standard": routes(settings.ollama_chat_model),
            "large": routes(settings.ollama_chat_model_large),
        },
        hard_max_output_tokens=settings.llm_hard_max_output_tokens,
    )


def build_conversation_deps(
    settings: Settings, db: Database, catalog: ChatbotCatalog, completion: ChatCompletionService
) -> ConversationDeps:
    """Binds the conversation use cases to their Postgres and logging adapters."""
    return ConversationDeps(
        uow=PgUnitOfWorkFactory(db),
        catalog=catalog,
        completion=completion,
        token_usage=PgTokenUsageService(db),
        events=LoggingEventPublisher(),
        config=ChatbotConfiguration(
            history_turns=settings.history_turns, max_message_chars=settings.max_message_chars
        ),
    )


async def build_services(settings: Settings) -> AppServices:
    tenants = TenantRegistry(
        load_manifest_dir(settings.tenant_manifest_dir, settings.manifest_variables())
    )
    db = build_database(settings, settings.database_url)
    await db.connect()
    ollama = build_ollama(settings, think=settings.ollama_think)
    try:
        retriever = HybridRetriever(ChunkStore(db), build_embedder(settings, ollama))
        product_catalog = PgProductCatalog(db)
        # The installed skills (all read-only); SKILLS.md describes each one.
        registry = SkillRegistry(
            [
                SiteSearchSkill(retriever, product_catalog),
                PageNavigatorSkill(),
                SuggestItemsSkill(product_catalog),
                ViewOrderSkill(),
                HandoffSkill(),
            ]
        )
        orchestrator = Orchestrator(
            build_gateway(settings, ollama),
            registry,
            max_tool_rounds=settings.max_tool_rounds,
            max_tool_calls_per_round=settings.max_tool_calls_per_round,
        )
        return AppServices(
            settings=settings,
            tenants=tenants,
            sessions=SessionIssuer(
                settings.session_secret.get_secret_value(), settings.session_ttl_s
            ),
            limiter=InMemoryRateLimiter(),
            conversation_deps=build_conversation_deps(settings, db, tenants, orchestrator),
            db=db,
            ollama=ollama,
        )
    except BaseException:
        # A half-built container must not leak the pool or the HTTP client.
        await ollama.aclose()
        await db.close()
        raise


@asynccontextmanager
async def chat_api_services(settings: Settings) -> AsyncIterator[AppServices]:
    """The API's services for one process lifetime: built on startup, closed on shutdown."""
    services = await build_services(settings)
    try:
        yield services
    finally:
        await services.aclose()


# ---- ingestion ---------------------------------------------------------------------------------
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
    return IngestionService(YamlManifestSource(settings.manifest_variables()), schema, pipelines)
