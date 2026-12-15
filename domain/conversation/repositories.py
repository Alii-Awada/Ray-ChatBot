"""Repository interfaces of the conversation context.

Implementations are bound to one tenant by the unit of work that hands them out, so
no method takes a tenant id; they must still filter by it explicitly (RLS is the
second line of defence, not the only one).
"""

from __future__ import annotations

import uuid
from typing import Protocol

from domain.conversation.conversation import Conversation, Message
from domain.conversation.values import Feedback, MessageStatus


class ConversationRepository(Protocol):
    async def get(self, conversation_id: uuid.UUID, *, lock: bool = False) -> Conversation | None:
        """``lock`` holds the row until the unit of work ends (serialises writers)."""
        ...

    async def add(self, conversation: Conversation) -> None: ...

    async def save(self, conversation: Conversation) -> None: ...

    async def delete(self, conversation_id: uuid.UUID) -> None: ...

    async def list_for_user(self, user_id: uuid.UUID, *, limit: int) -> list[Conversation]:
        """Most recently updated first."""
        ...


class MessageRepository(Protocol):
    async def add(self, message: Message) -> None: ...

    async def save(self, message: Message) -> None:
        """Persist a status change; content is immutable."""
        ...

    async def get(self, message_id: uuid.UUID) -> Message | None: ...

    async def recent(
        self,
        conversation_id: uuid.UUID,
        *,
        limit: int,
        before_seq: int | None = None,
        status: MessageStatus | None = None,
    ) -> list[Message]:
        """The latest ``limit`` messages before ``before_seq``, oldest first."""
        ...


class FeedbackRepository(Protocol):
    async def upsert(self, feedback: Feedback) -> None: ...
