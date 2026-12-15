"""Interfaces the conversation use cases need from the outside world.

Infrastructure implements them (Postgres unit of work, token-usage table, event log);
the delivery layer implements ``CurrentUserService`` from the verified session.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from types import TracebackType
from typing import Literal, Protocol

from domain.conversation.events import DomainEvent
from domain.conversation.guardrails import GuardrailResult
from domain.conversation.history import HistoryTurn
from domain.conversation.repositories import (
    ConversationRepository,
    FeedbackRepository,
    MessageRepository,
)
from domain.conversation.values import ChatbotConfiguration, TokenUsage, User
from domain.skills.contract import OrderSnapshot, ProductOffer
from domain.tenancy.manifest import TenantManifest


class UnitOfWork(Protocol):
    """One tenant-scoped transaction. Nothing is kept unless ``commit`` is called."""

    @property
    def conversations(self) -> ConversationRepository: ...

    @property
    def messages(self) -> MessageRepository: ...

    @property
    def feedback(self) -> FeedbackRepository: ...

    async def __aenter__(self) -> UnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...


UnitOfWorkFactory = Callable[[str], UnitOfWork]  # tenant_id -> unit of work


class CurrentUserService(Protocol):
    def current(self) -> User: ...


@dataclass(frozen=True)
class TurnEvent:
    """One event of an assistant turn: a streamed token, a tool being run, products to offer,
    or the final answer.

    Only the ``final`` event carries ``result`` (the guarded answer) and ``usage``; a
    ``products`` event (at most one, just before ``final``) carries the products the
    visitor can add to the site's cart with one click.
    """

    kind: Literal["token", "tool", "products", "final"]
    text: str = ""
    tool: str = ""
    result: GuardrailResult | None = None
    usage: TokenUsage | None = None
    products: tuple[ProductOffer, ...] = ()


class ChatCompletionService(Protocol):
    """Produces one assistant turn: streamed tokens, tool activity, then a final answer.

    The built-in implementation is the ``Orchestrator`` (tool loop, guardrails, scope
    policy), which reaches the model through the provider-agnostic ``LLMGateway``; the
    provider itself (Ollama today) is swapped in the llm context, not here.
    """

    def run_turn(
        self,
        manifest: TenantManifest,
        history: list[HistoryTurn],
        user_message: str,
        *,
        order: OrderSnapshot | None = None,
    ) -> AsyncIterator[TurnEvent]:
        """``order``: the cart and orders the website shared with this message, if any."""
        ...


class TokenUsageService(Protocol):
    async def record(
        self,
        tenant_id: str,
        conversation_id: uuid.UUID,
        message_id: uuid.UUID,
        usage: TokenUsage,
    ) -> None: ...


class DomainEventPublisher(Protocol):
    async def publish(self, events: Sequence[DomainEvent]) -> None: ...


class ChatbotCatalog(Protocol):
    """Looks up a tenant's chatbot (its manifest). ``TenantRegistry`` satisfies it."""

    def get(self, tenant_id: str) -> TenantManifest: ...


Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class ConversationDeps:
    """Long-lived collaborators shared by every conversation use case."""

    uow: UnitOfWorkFactory
    catalog: ChatbotCatalog
    completion: ChatCompletionService
    token_usage: TokenUsageService
    events: DomainEventPublisher
    config: ChatbotConfiguration
    clock: Clock = utc_now
