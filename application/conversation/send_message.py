"""The ``SendMessage`` use case.

It runs in two phases so the delivery layer can answer errors with a status code before
it starts streaming:

``SendMessage.execute`` (synchronous part, errors raise)
  1. validate the request
  2. retrieve the conversation
  3. verify ownership and that it accepts messages
  4. create and persist the user's message
  5. retrieve the conversation context

``PendingReply.events`` (streamed part, errors become a ``ReplyFailed`` event)
  6. invoke the AI completion service, streaming its tokens
  7. create the assistant response
  8. persist the assistant response
  9. record token usage
  10. return the response (``ReplyCompleted``)

Failure handling: once step 4 has committed, the user message exists. If anything in
steps 6-8 fails, or the client goes away mid-stream, the message is marked ``failed``
in its own transaction (a compensating action), so it stays in the history, flagged,
and is left out of every later context. Token usage is recorded on a best-effort basis
after the reply is stored: losing a usage row never loses an answer.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal

from application.conversation._common import load_owned, publish
from application.conversation.dto import MessageView
from application.conversation.errors import (
    MessageTooLong,
    ValidationFailed,
    translates_domain_errors,
)
from application.conversation.ports import ConversationDeps, CurrentUserService, TurnEvent
from domain.conversation.context import select_context
from domain.conversation.conversation import Message
from domain.conversation.guardrails import GuardrailResult
from domain.conversation.history import HistoryTurn
from domain.conversation.values import CitationRef, MessageStatus, TokenUsage, User
from domain.llm.types import LLMError
from domain.skills.contract import OrderSnapshot
from domain.tenancy.manifest import TenantManifest

logger = logging.getLogger("conversation.send_message")


def clean_message(content: str) -> str:
    """A visitor's message without control characters (newlines and tabs kept), trimmed.

    Every delivery adapter gets the same text: invisible characters never reach the
    model, the database or the logs.
    """
    return "".join(ch for ch in content if ch.isprintable() or ch in "\n\t").strip()


@dataclass(frozen=True)
class ReplyDelta:
    text: str


@dataclass(frozen=True)
class ToolActivity:
    tool: str


@dataclass(frozen=True)
class ProductItem:
    """A product the visitor can add to the site's own cart with one click."""

    sku: str
    name: str
    price: str
    url: str


@dataclass(frozen=True)
class ProductSuggestions:
    """Products for the widget's "Add to order" card and the site's checkout page.

    Nothing is ordered or added here: the widget hands a clicked product to the website's
    own cart, and the website's checkout (``checkout_url``) places the order.
    """

    items: tuple[ProductItem, ...]
    checkout_url: str | None


@dataclass(frozen=True)
class ReplyCompleted:
    message: MessageView
    usage: TokenUsage


@dataclass(frozen=True)
class ReplyFailed:
    user_message_id: uuid.UUID
    reason: Literal["unavailable", "internal"]


SendMessageEvent = ReplyDelta | ToolActivity | ProductSuggestions | ReplyCompleted | ReplyFailed


class SendMessage:
    def __init__(self, deps: ConversationDeps, current_user: CurrentUserService) -> None:
        self._deps = deps
        self._current = current_user

    @translates_domain_errors
    async def execute(
        self, conversation_id: uuid.UUID, content: str, order: object = None
    ) -> PendingReply:
        """``order``: the cart and orders the website shared with this message (raw JSON);
        a malformed one is dropped, never an error, so a broken site cart can't break chat."""
        deps = self._deps
        user = self._current.current()
        text = self._validate(content)
        snapshot = OrderSnapshot.parse(order)
        if order is not None and snapshot is None:
            logger.warning("order_snapshot_ignored")
        manifest = deps.catalog.get(user.tenant_id)
        turns = deps.config.history_turns
        async with deps.uow(user.tenant_id) as uow:
            conversation = await load_owned(uow, conversation_id, user, lock=True)
            message = conversation.post_user_message(text, now=deps.clock())
            await uow.messages.add(message)
            await uow.conversations.save(conversation)
            earlier = await uow.messages.recent(
                conversation.id,
                limit=turns * 2,
                before_seq=message.seq,
                status=MessageStatus.COMPLETE,
            )
            await uow.commit()
        await publish(deps.events, conversation.pull_events())
        context = select_context(earlier, turns=turns)
        return PendingReply(deps, user, manifest, message, context, order=snapshot)

    def _validate(self, content: str) -> str:
        text = clean_message(content)
        if not text:
            raise ValidationFailed("message is empty")
        if len(text) > self._deps.config.max_message_chars:
            raise MessageTooLong(f"message exceeds {self._deps.config.max_message_chars} chars")
        return text


class PendingReply:
    """The user's message is stored; iterate ``events()`` to produce and store the reply."""

    def __init__(
        self,
        deps: ConversationDeps,
        user: User,
        manifest: TenantManifest,
        message: Message,
        context: list[HistoryTurn],
        *,
        order: OrderSnapshot | None = None,
    ) -> None:
        self._deps = deps
        self._order = order
        self._user = user
        self._manifest = manifest
        self._message = message
        self._context = context

    @property
    def user_message(self) -> MessageView:
        return MessageView.of(self._message)

    async def events(self) -> AsyncIterator[SendMessageEvent]:
        settled = False  # True once the turn has either been stored or marked failed
        try:
            result: GuardrailResult | None = None
            tokens = TokenUsage(model="")
            async for event in self._deps.completion.run_turn(
                self._manifest, self._context, self._message.content, order=self._order
            ):
                if event.kind == "token":
                    yield ReplyDelta(event.text)
                elif event.kind == "tool":
                    yield ToolActivity(event.tool)
                elif event.kind == "products" and event.products:
                    yield self._suggestions(event)
                elif event.kind == "final":
                    result, tokens = event.result, event.usage or tokens
            if result is None:
                raise RuntimeError("the completion service ended without an answer")
            reply = await self._store_reply(result, tokens)
            settled = True
            await self._record_usage(reply, tokens)
        except LLMError:
            logger.exception("completion_failed")
            settled = True
            await self._mark_failed()
            yield ReplyFailed(self._message.id, "unavailable")
            return
        except Exception:
            logger.exception("send_message_failed")
            settled = True
            await self._mark_failed()
            yield ReplyFailed(self._message.id, "internal")
            return
        finally:
            if not settled:  # the consumer stopped early: client disconnect or cancellation
                await asyncio.shield(self._mark_failed())
        yield ReplyCompleted(MessageView.of(reply), tokens)

    def _suggestions(self, event: TurnEvent) -> ProductSuggestions:
        checkout = self._manifest.skills.suggest_items.checkout_url
        return ProductSuggestions(
            items=tuple(ProductItem(p.sku, p.name, p.price, p.url) for p in event.products),
            checkout_url=str(checkout) if checkout is not None else None,
        )

    async def _store_reply(self, result: GuardrailResult, tokens: TokenUsage) -> Message:
        deps = self._deps
        async with deps.uow(self._user.tenant_id) as uow:
            conversation = await load_owned(
                uow, self._message.conversation_id, self._user, lock=True
            )
            reply = conversation.add_assistant_reply(
                self._message,
                result.text,
                now=deps.clock(),
                citations=tuple(CitationRef(n, c.title, c.url) for n, c in result.citations),
                grounded=result.grounded,
                model=tokens.model or None,
            )
            await uow.messages.add(reply)
            await uow.conversations.save(conversation)
            await uow.commit()
        await publish(deps.events, conversation.pull_events())
        return reply

    async def _record_usage(self, reply: Message, tokens: TokenUsage) -> None:
        try:
            await self._deps.token_usage.record(
                self._user.tenant_id, reply.conversation_id, reply.id, tokens
            )
        except Exception:
            logger.exception("token_usage_not_recorded", extra={"message_id": str(reply.id)})

    async def _mark_failed(self) -> None:
        deps = self._deps
        try:
            async with deps.uow(self._user.tenant_id) as uow:
                conversation = await uow.conversations.get(self._message.conversation_id, lock=True)
                stored = await uow.messages.get(self._message.id)
                if conversation is None or stored is None:  # deleted while the reply ran
                    logger.warning("mark_failed_gone", extra={"message_id": str(self._message.id)})
                    return
                if stored.status is MessageStatus.FAILED:
                    return
                failed = conversation.mark_failed(stored, now=deps.clock())
                await uow.messages.save(failed)
                await uow.conversations.save(conversation)
                await uow.commit()
            await publish(deps.events, conversation.pull_events())
        except Exception:
            logger.exception("mark_failed_failed", extra={"message_id": str(self._message.id)})
