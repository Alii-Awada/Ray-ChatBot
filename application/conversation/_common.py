"""Helpers shared by the conversation use cases."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence

from application.conversation.errors import ConversationNotFound
from application.conversation.ports import DomainEventPublisher, UnitOfWork
from domain.conversation.conversation import Conversation
from domain.conversation.events import DomainEvent
from domain.conversation.values import User

logger = logging.getLogger("conversation")


async def load_owned(
    uow: UnitOfWork, conversation_id: uuid.UUID, user: User, *, lock: bool = False
) -> Conversation:
    """The user's conversation. Raises ``ConversationNotFound``, or the domain's
    ``ConversationAccessDenied``, which the use-case boundary turns into ``ConversationNotFound``.
    """
    conversation = await uow.conversations.get(conversation_id, lock=lock)
    if conversation is None:
        raise ConversationNotFound(str(conversation_id))
    conversation.ensure_owned_by(user)
    return conversation


async def publish(publisher: DomainEventPublisher, events: Sequence[DomainEvent]) -> None:
    """Events are published after commit; a publishing failure never undoes the commit."""
    if not events:
        return
    try:
        await publisher.publish(events)
    except Exception:
        logger.exception("event_publish_failed", extra={"events": [e.name for e in events]})
