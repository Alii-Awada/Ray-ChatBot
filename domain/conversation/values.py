"""Value objects of the conversation context: immutable, validated on creation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum

from domain.conversation.errors import InvariantViolation


class Role(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class ConversationStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class MessageStatus(StrEnum):
    COMPLETE = "complete"
    FAILED = "failed"  # a user message whose reply could not be produced or stored


@dataclass(frozen=True)
class User:
    """The person chatting: an anonymous widget visitor, scoped to one tenant.

    Its id is minted when the widget opens a session and travels in the session token;
    there are no accounts in Phase 1.
    """

    id: uuid.UUID
    tenant_id: str

    def __post_init__(self) -> None:
        if not self.tenant_id:
            raise InvariantViolation("a user belongs to a tenant")


@dataclass(frozen=True)
class CitationRef:
    """A numbered source shown under an assistant answer."""

    n: int
    title: str
    url: str

    def __post_init__(self) -> None:
        if self.n < 1:
            raise InvariantViolation("citation numbers start at 1")
        if not self.url:
            raise InvariantViolation("a citation needs a url")


@dataclass(frozen=True)
class TokenUsage:
    """Tokens one assistant reply consumed, across all of its model calls."""

    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def __post_init__(self) -> None:
        if self.prompt_tokens < 0 or self.completion_tokens < 0:
            raise InvariantViolation("token counts cannot be negative")


@dataclass(frozen=True)
class ChatbotConfiguration:
    """Conversation limits the chatbot applies to every tenant.

    The tenant-specific part of a chatbot (persona, scope, skills, branding) is its
    ``TenantManifest`` in the tenancy context.
    """

    history_turns: int = 6
    max_message_chars: int = 2000

    def __post_init__(self) -> None:
        if not 0 <= self.history_turns <= 50:
            raise InvariantViolation("history_turns must be between 0 and 50")
        if self.max_message_chars < 1:
            raise InvariantViolation("max_message_chars must be positive")


@dataclass(frozen=True)
class Feedback:
    """A thumbs up (1) or down (-1) on one assistant message."""

    message_id: uuid.UUID
    rating: int
    comment: str | None = None

    def __post_init__(self) -> None:
        if self.rating not in (1, -1):
            raise InvariantViolation("rating must be 1 or -1")
        if self.comment is not None and len(self.comment) > 1000:
            raise InvariantViolation("comment is limited to 1000 characters")
