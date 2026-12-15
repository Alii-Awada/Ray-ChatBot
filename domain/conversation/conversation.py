"""The ``Conversation`` aggregate root and its ``Message`` entity.

Business rules enforced here:

- A conversation belongs to exactly one user, in that user's tenant.
- A message belongs to exactly one conversation, and is created only through it.
- An archived conversation accepts no new messages.
- Messages keep their chronological order: each gets the next sequence number and a
  timestamp no earlier than the previous message's.
- An assistant reply references its conversation and answers one of its user messages.
- State transitions are validated: active -> archived only; complete -> failed only,
  and only for user messages.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime

from domain.conversation.errors import (
    ConversationAccessDenied,
    ConversationArchivedError,
    InvalidStateTransition,
    InvariantViolation,
    MessageNotRateable,
)
from domain.conversation.events import (
    ConversationArchived,
    ConversationDeleted,
    ConversationStarted,
    DomainEvent,
    MessageFailed,
    MessagePosted,
)
from domain.conversation.values import (
    CitationRef,
    ConversationStatus,
    Feedback,
    MessageStatus,
    Role,
    User,
)

_TRANSITIONS: dict[ConversationStatus, frozenset[ConversationStatus]] = {
    ConversationStatus.ACTIVE: frozenset({ConversationStatus.ARCHIVED}),
    ConversationStatus.ARCHIVED: frozenset(),
}


@dataclass(frozen=True)
class Message:
    id: uuid.UUID
    conversation_id: uuid.UUID
    seq: int
    role: Role
    content: str
    created_at: datetime
    status: MessageStatus = MessageStatus.COMPLETE
    citations: tuple[CitationRef, ...] = ()
    grounded: bool | None = None
    model: str | None = None

    def __post_init__(self) -> None:
        if self.seq < 1:
            raise InvariantViolation("message sequence numbers start at 1")
        if self.role is Role.USER and not self.content.strip():
            raise InvariantViolation("a user message cannot be empty")
        if self.role is Role.USER and (self.citations or self.grounded is not None):
            raise InvariantViolation("only assistant messages carry citations")


@dataclass(eq=False)
class Conversation:
    id: uuid.UUID
    tenant_id: str
    user_id: uuid.UUID
    manifest_version: int
    created_at: datetime
    updated_at: datetime
    status: ConversationStatus = ConversationStatus.ACTIVE
    last_seq: int = 0
    _events: list[DomainEvent] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        if not self.tenant_id:
            raise InvariantViolation("a conversation belongs to a tenant")
        if self.last_seq < 0:
            raise InvariantViolation("last_seq cannot be negative")

    # ---- factory ---------------------------------------------------------------------

    @classmethod
    def start(
        cls,
        user: User,
        *,
        manifest_version: int,
        now: datetime,
        conversation_id: uuid.UUID | None = None,
    ) -> Conversation:
        conversation = cls(
            id=conversation_id or uuid.uuid4(),
            tenant_id=user.tenant_id,
            user_id=user.id,
            manifest_version=manifest_version,
            created_at=now,
            updated_at=now,
        )
        conversation._record(ConversationStarted(user.tenant_id, conversation.id, now, user.id))
        return conversation

    # ---- queries -----------------------------------------------------------------------

    @property
    def is_archived(self) -> bool:
        return self.status is ConversationStatus.ARCHIVED

    def is_owned_by(self, user: User) -> bool:
        return self.user_id == user.id and self.tenant_id == user.tenant_id

    def ensure_owned_by(self, user: User) -> None:
        if not self.is_owned_by(user):
            raise ConversationAccessDenied(str(self.id))

    # ---- commands ----------------------------------------------------------------------

    def post_user_message(self, content: str, *, now: datetime) -> Message:
        self._ensure_accepts_messages()
        return self._append(Role.USER, content.strip(), now)

    def add_assistant_reply(
        self,
        reply_to: Message,
        content: str,
        *,
        now: datetime,
        citations: tuple[CitationRef, ...] = (),
        grounded: bool,
        model: str | None,
    ) -> Message:
        self._ensure_accepts_messages()
        self._ensure_contains(reply_to)
        if reply_to.role is not Role.USER:
            raise InvariantViolation("an assistant reply answers a user message")
        if reply_to.status is not MessageStatus.COMPLETE:
            raise InvalidStateTransition("cannot answer a failed message")
        return self._append(
            Role.ASSISTANT, content, now, citations=citations, grounded=grounded, model=model
        )

    def mark_failed(self, message: Message, *, now: datetime) -> Message:
        """The reply to ``message`` could not be produced; keep it, flagged, out of context."""
        self._ensure_contains(message)
        if message.role is not Role.USER:
            raise InvalidStateTransition("only user messages can be marked failed")
        if message.status is not MessageStatus.COMPLETE:
            raise InvalidStateTransition(f"message is already {message.status}")
        self.updated_at = max(self.updated_at, now)
        self._record(MessageFailed(self.tenant_id, self.id, now, message.id))
        return replace(message, status=MessageStatus.FAILED)

    def rate(self, message: Message, rating: int, comment: str | None = None) -> Feedback:
        """Feedback on one of this conversation's assistant replies; nothing else is rateable."""
        if message.conversation_id != self.id or message.role is not Role.ASSISTANT:
            raise MessageNotRateable(str(message.id))
        return Feedback(message_id=message.id, rating=rating, comment=comment)

    def archive(self, *, now: datetime) -> None:
        self._transition(ConversationStatus.ARCHIVED, now)
        self._record(ConversationArchived(self.tenant_id, self.id, now))

    def delete(self, *, now: datetime) -> None:
        """Record the deletion; the repository removes the conversation and its messages."""
        self._record(ConversationDeleted(self.tenant_id, self.id, now))

    def pull_events(self) -> list[DomainEvent]:
        events, self._events = self._events, []
        return events

    # ---- internals ---------------------------------------------------------------------

    def _append(
        self,
        role: Role,
        content: str,
        now: datetime,
        *,
        citations: tuple[CitationRef, ...] = (),
        grounded: bool | None = None,
        model: str | None = None,
    ) -> Message:
        # Never go back in time, even if clocks drift between API workers.
        created_at = max(now, self.updated_at)
        message = Message(
            id=uuid.uuid4(),
            conversation_id=self.id,
            seq=self.last_seq + 1,
            role=role,
            content=content,
            created_at=created_at,
            citations=citations,
            grounded=grounded,
            model=model,
        )
        self.last_seq = message.seq
        self.updated_at = created_at
        self._record(
            MessagePosted(self.tenant_id, self.id, created_at, message.id, role, message.seq)
        )
        return message

    def _ensure_accepts_messages(self) -> None:
        if self.is_archived:
            raise ConversationArchivedError(str(self.id))

    def _ensure_contains(self, message: Message) -> None:
        if message.conversation_id != self.id or not 1 <= message.seq <= self.last_seq:
            raise InvariantViolation("message does not belong to this conversation")

    def _transition(self, target: ConversationStatus, now: datetime) -> None:
        if target not in _TRANSITIONS[self.status]:
            raise InvalidStateTransition(f"conversation cannot go from {self.status} to {target}")
        self.status = target
        self.updated_at = max(self.updated_at, now)

    def _record(self, event: DomainEvent) -> None:
        self._events.append(event)
