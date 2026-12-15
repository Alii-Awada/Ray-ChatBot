"""Domain events raised by the ``Conversation`` aggregate.

Events carry ids and state only, never message content, so publishing them (to logs
today, to a queue later) cannot leak what a visitor typed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from domain.conversation.values import Role


@dataclass(frozen=True)
class DomainEvent:
    tenant_id: str
    conversation_id: uuid.UUID
    occurred_at: datetime

    @property
    def name(self) -> str:
        return type(self).__name__


@dataclass(frozen=True)
class ConversationStarted(DomainEvent):
    user_id: uuid.UUID


@dataclass(frozen=True)
class MessagePosted(DomainEvent):
    message_id: uuid.UUID
    role: Role
    seq: int


@dataclass(frozen=True)
class MessageFailed(DomainEvent):
    message_id: uuid.UUID


@dataclass(frozen=True)
class ConversationArchived(DomainEvent):
    pass


@dataclass(frozen=True)
class ConversationDeleted(DomainEvent):
    pass
