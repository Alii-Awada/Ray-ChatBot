"""Dependency injection for the chat API: builds every long-lived dependency once per
process and binds the ports to their adapters.

``AppServices`` satisfies the presentation layer's ``HttpServices`` protocol, which exposes
only use cases and ports; ``chat_api_services`` builds it and releases it on shutdown.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from application.conversation.orchestrator import Orchestrator
from application.conversation.ports import (
    ChatbotCatalog,
    ChatCompletionService,
    ConversationDeps,
)
from application.conversation.sessions import StartSession
from application.knowledge.retrieval import HybridRetriever
from application.llm.gateway import LLMGateway, Route
from application.shared.health import CheckReadiness
from application.shared.rate_limit import RateLimiter
from application.skills.registry import SkillRegistry
from application.tenancy.rate_limit import ThrottleRequests
from application.tenancy.sessions import AuthenticateSession
from application.tenancy.tenant_registry import TenantRegistry
from domain.conversation.values import ChatbotConfiguration
from domain.tenancy.session import SessionTokenService
from infrastructure.commerce.pg_catalog import PgProductCatalog
from infrastructure.configuration.settings import Settings
from infrastructure.conversation.event_log import LoggingEventPublisher
from infrastructure.conversation.pg_token_usage import PgTokenUsageService
from infrastructure.conversation.pg_unit_of_work import PgUnitOfWorkFactory
from infrastructure.dependency_injection.common import (
    build_database,
    build_embedder,
    build_ollama,
)
from infrastructure.knowledge.pg_chunk_store import ChunkStore
from infrastructure.llm.ollama import OllamaClient
from infrastructure.shared.database import Database
from infrastructure.shared.rate_limiter import InMemoryRateLimiter
from infrastructure.skills.handoff import HandoffSkill
from infrastructure.skills.page_navigator import PageNavigatorSkill
from infrastructure.skills.site_search import SiteSearchSkill
from infrastructure.skills.suggest_items import SuggestItemsSkill
from infrastructure.skills.view_order import ViewOrderSkill
from infrastructure.tenancy.manifest_loader import load_manifest_dir
from infrastructure.tenancy.session_tokens import SessionIssuer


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
    tenants = TenantRegistry(load_manifest_dir(settings.tenant_manifest_dir))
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
