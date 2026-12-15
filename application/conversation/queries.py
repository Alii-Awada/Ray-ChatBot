"""Query use cases: read a conversation, a user's conversations, a conversation's messages."""

from __future__ import annotations

import uuid

from application.conversation._common import load_owned
from application.conversation.dto import ConversationView, MessageView
from application.conversation.errors import translates_domain_errors
from application.conversation.ports import ConversationDeps, CurrentUserService

MAX_PAGE = 100


class GetConversation:
    def __init__(self, deps: ConversationDeps, current_user: CurrentUserService) -> None:
        self._deps = deps
        self._current = current_user

    @translates_domain_errors
    async def execute(self, conversation_id: uuid.UUID) -> ConversationView:
        user = self._current.current()
        async with self._deps.uow(user.tenant_id) as uow:
            return ConversationView.of(await load_owned(uow, conversation_id, user))


class ListConversations:
    def __init__(self, deps: ConversationDeps, current_user: CurrentUserService) -> None:
        self._deps = deps
        self._current = current_user

    @translates_domain_errors
    async def execute(self, *, limit: int = 20) -> list[ConversationView]:
        user = self._current.current()
        async with self._deps.uow(user.tenant_id) as uow:
            found = await uow.conversations.list_for_user(
                user.id, limit=max(1, min(limit, MAX_PAGE))
            )
        return [ConversationView.of(c) for c in found]


class GetConversationHistory:
    def __init__(self, deps: ConversationDeps, current_user: CurrentUserService) -> None:
        self._deps = deps
        self._current = current_user

    @translates_domain_errors
    async def execute(
        self, conversation_id: uuid.UUID, *, limit: int = 50, before_seq: int | None = None
    ) -> list[MessageView]:
        """Messages in chronological order; page backwards with ``before_seq``."""
        user = self._current.current()
        async with self._deps.uow(user.tenant_id) as uow:
            conversation = await load_owned(uow, conversation_id, user)
            messages = await uow.messages.recent(
                conversation.id, limit=max(1, min(limit, MAX_PAGE)), before_seq=before_seq
            )
        return [MessageView.of(m) for m in messages]
