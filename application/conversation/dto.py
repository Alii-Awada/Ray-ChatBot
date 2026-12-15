"""Read models the use cases return; the delivery layer maps them to its own DTOs."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from domain.conversation.conversation import Conversation, Message
from domain.conversation.values import (
    CitationRef,
    ConversationStatus,
    MessageStatus,
    Role,
)


@dataclass(frozen=True)
class ConversationView:
    id: uuid.UUID
    status: ConversationStatus
    message_count: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, conversation: Conversation) -> ConversationView:
        return cls(
            id=conversation.id,
            status=conversation.status,
            message_count=conversation.last_seq,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
        )


@dataclass(frozen=True)
class MessageView:
    id: uuid.UUID
    conversation_id: uuid.UUID
    seq: int
    role: Role
    content: str
    status: MessageStatus
    citations: tuple[CitationRef, ...]
    grounded: bool | None
    created_at: datetime

    @classmethod
    def of(cls, message: Message) -> MessageView:
        return cls(
            id=message.id,
            conversation_id=message.conversation_id,
            seq=message.seq,
            role=message.role,
            content=message.content,
            status=message.status,
            citations=message.citations,
            grounded=message.grounded,
            created_at=message.created_at,
        )
