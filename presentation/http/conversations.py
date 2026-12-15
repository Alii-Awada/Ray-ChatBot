"""Conversations REST API, for the session's visitor.

Authentication is the widget session token (Bearer, origin-bound). A visitor sees only
the conversations they own; any other id answers 404.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import StreamingResponse

from presentation.http.dependencies import (
    ArchiveConversationUC,
    CreateConversationUC,
    CurrentUser,
    DeleteConversationUC,
    GetConversationUC,
    HistoryUC,
    ListConversationsUC,
    SendMessageUC,
    SubmitFeedbackUC,
    Svc,
    enforce_rate_limit,
)
from presentation.http.schemas import (
    ConversationListOut,
    ConversationOut,
    ErrorOut,
    FeedbackCreate,
    MessageCreate,
    MessageListOut,
    MessageOut,
)
from presentation.http.sse import reply_stream

_ERRORS: dict[int | str, dict[str, object]] = {
    404: {"model": ErrorOut, "description": "Conversation not found (or not yours)"},
}
router = APIRouter(prefix="/api/conversations", tags=["conversations"], responses=_ERRORS)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ConversationOut)
async def create_conversation(
    request: Request, svc: Svc, user: CurrentUser, create: CreateConversationUC
) -> ConversationOut:
    enforce_rate_limit(request, svc, "session", user.current().tenant_id)
    return ConversationOut.of(await create.execute())


@router.get("", response_model=ConversationListOut)
async def list_conversations(
    list_uc: ListConversationsUC, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> ConversationListOut:
    return ConversationListOut(
        items=[ConversationOut.of(v) for v in await list_uc.execute(limit=limit)]
    )


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(conversation_id: uuid.UUID, get: GetConversationUC) -> ConversationOut:
    return ConversationOut.of(await get.execute(conversation_id))


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: uuid.UUID, delete: DeleteConversationUC) -> None:
    await delete.execute(conversation_id)


@router.post(
    "/{conversation_id}/archive",
    response_model=ConversationOut,
    responses={409: {"model": ErrorOut, "description": "Already archived"}},
)
async def archive_conversation(
    conversation_id: uuid.UUID, archive: ArchiveConversationUC
) -> ConversationOut:
    return ConversationOut.of(await archive.execute(conversation_id))


@router.post(
    "/{conversation_id}/messages",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {}}, "description": "The reply, as SSE"},
        409: {"model": ErrorOut, "description": "Conversation is archived"},
        413: {"model": ErrorOut, "description": "Message too long"},
    },
)
async def post_message(
    conversation_id: uuid.UUID,
    body: MessageCreate,
    request: Request,
    svc: Svc,
    user: CurrentUser,
    send: SendMessageUC,
) -> StreamingResponse:
    enforce_rate_limit(request, svc, "chat", user.current().tenant_id)
    pending = await send.execute(conversation_id, body.content)
    return reply_stream(pending)


@router.get("/{conversation_id}/messages", response_model=MessageListOut)
async def list_messages(
    conversation_id: uuid.UUID,
    history: HistoryUC,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: Annotated[
        int | None, Query(ge=1, description="Only messages with seq < before")
    ] = None,
) -> MessageListOut:
    views = await history.execute(conversation_id, limit=limit, before_seq=before)
    return MessageListOut(items=[MessageOut.of(v) for v in views])


@router.post(
    "/{conversation_id}/messages/{message_id}/feedback",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": ErrorOut, "description": "Not an assistant reply of yours"}},
)
async def rate_message(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: FeedbackCreate,
    submit: SubmitFeedbackUC,
) -> None:
    """Rate one assistant reply of the conversation (thumbs up or down, optional comment)."""
    await submit.execute(conversation_id, message_id, body.rating, body.comment)
