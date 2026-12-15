"""Request and response DTOs of the HTTP API (the wire format, separate from the domain)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from application.conversation.dto import ConversationView, MessageView
from application.conversation.send_message import clean_message


def _clean_text(v: str) -> str:
    v = clean_message(v)  # SendMessage cleans again; this keeps the 422 for blank input
    if not v:
        raise ValueError("message is empty")
    return v


# ---- widget session API (/v1) ------------------------------------------------------


class SessionRequest(BaseModel):
    widget_key: str = Field(min_length=16, max_length=128)
    locale: str | None = Field(default=None, max_length=10)


class SessionResponse(BaseModel):
    session_token: str
    expires_in: int
    conversation_id: uuid.UUID
    branding: dict[str, Any]
    languages: list[str]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    order: dict[str, Any] | None = Field(
        default=None,
        description="The visitor's cart and recent orders as the website shares them "
        "({cart: [{id, name, price, qty}], orders: [{number, placed_at, mode, when, status, "
        "cancellable, items, total}]}), read by the view_order skill. Optional; a malformed "
        "one is ignored. Other fields (names, phones, addresses) are dropped.",
    )

    @field_validator("message")
    @classmethod
    def _clean(cls, v: str) -> str:
        return _clean_text(v)


class FeedbackCreate(BaseModel):
    """A thumbs up or down on one assistant reply, with an optional comment."""

    rating: int = Field(description="1 = thumbs up, -1 = thumbs down")
    comment: str | None = Field(default=None, max_length=1000)

    @field_validator("rating")
    @classmethod
    def _rating(cls, v: int) -> int:
        if v not in (1, -1):
            raise ValueError("rating must be 1 or -1")
        return v


class FeedbackRequest(FeedbackCreate):
    """Widget feedback; the conversation defaults to the session's own."""

    message_id: uuid.UUID
    conversation_id: uuid.UUID | None = Field(
        default=None, description="Defaults to the session's conversation"
    )


# ---- conversations API (/api/conversations) ----------------------------------------


class MessageCreate(BaseModel):
    content: str = Field(min_length=1)

    @field_validator("content")
    @classmethod
    def _clean(cls, v: str) -> str:
        return _clean_text(v)


class ConversationOut(BaseModel):
    id: uuid.UUID
    status: Literal["active", "archived"]
    message_count: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, view: ConversationView) -> ConversationOut:
        return cls(
            id=view.id,
            status=view.status.value,
            message_count=view.message_count,
            created_at=view.created_at,
            updated_at=view.updated_at,
        )


class ConversationListOut(BaseModel):
    items: list[ConversationOut]


class CitationOut(BaseModel):
    n: int
    title: str
    url: str


class MessageOut(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    seq: int
    role: Literal["user", "assistant"]
    content: str
    status: Literal["complete", "failed"]
    citations: list[CitationOut]
    grounded: bool | None
    created_at: datetime

    @classmethod
    def of(cls, view: MessageView) -> MessageOut:
        return cls(
            id=view.id,
            conversation_id=view.conversation_id,
            seq=view.seq,
            role=view.role.value,
            content=view.content,
            status=view.status.value,
            citations=[CitationOut(n=c.n, title=c.title, url=c.url) for c in view.citations],
            grounded=view.grounded,
            created_at=view.created_at,
        )


class MessageListOut(BaseModel):
    items: list[MessageOut]


class ErrorOut(BaseModel):
    detail: str
    code: str
