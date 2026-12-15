"""Command use cases: create, archive and delete a conversation, rate a reply.

``SendMessage`` has its own module (``send_message.py``).
"""

from __future__ import annotations

import uuid

from application.conversation._common import load_owned, publish
from application.conversation.dto import ConversationView
from application.conversation.errors import MessageNotFound, translates_domain_errors
from application.conversation.ports import ConversationDeps, CurrentUserService
from domain.conversation.conversation import Conversation


class CreateConversation:
    def __init__(self, deps: ConversationDeps, current_user: CurrentUserService) -> None:
        self._deps = deps
        self._current = current_user

    @translates_domain_errors
    async def execute(self, *, conversation_id: uuid.UUID | None = None) -> ConversationView:
        user = self._current.current()
        manifest = self._deps.catalog.get(user.tenant_id)
        conversation = Conversation.start(
            user,
            manifest_version=manifest.version,
            now=self._deps.clock(),
            conversation_id=conversation_id,
        )
        async with self._deps.uow(user.tenant_id) as uow:
            await uow.conversations.add(conversation)
            await uow.commit()
        await publish(self._deps.events, conversation.pull_events())
        return ConversationView.of(conversation)


class ArchiveConversation:
    def __init__(self, deps: ConversationDeps, current_user: CurrentUserService) -> None:
        self._deps = deps
        self._current = current_user

    @translates_domain_errors
    async def execute(self, conversation_id: uuid.UUID) -> ConversationView:
        user = self._current.current()
        async with self._deps.uow(user.tenant_id) as uow:
            conversation = await load_owned(uow, conversation_id, user, lock=True)
            conversation.archive(now=self._deps.clock())
            await uow.conversations.save(conversation)
            await uow.commit()
        await publish(self._deps.events, conversation.pull_events())
        return ConversationView.of(conversation)


class DeleteConversation:
    def __init__(self, deps: ConversationDeps, current_user: CurrentUserService) -> None:
        self._deps = deps
        self._current = current_user

    @translates_domain_errors
    async def execute(self, conversation_id: uuid.UUID) -> None:
        """Removes the conversation with its messages and feedback (token usage is kept)."""
        user = self._current.current()
        async with self._deps.uow(user.tenant_id) as uow:
            conversation = await load_owned(uow, conversation_id, user, lock=True)
            conversation.delete(now=self._deps.clock())
            await uow.conversations.delete(conversation.id)
            await uow.commit()
        await publish(self._deps.events, conversation.pull_events())


class SubmitFeedback:
    def __init__(self, deps: ConversationDeps, current_user: CurrentUserService) -> None:
        self._deps = deps
        self._current = current_user

    @translates_domain_errors
    async def execute(
        self, conversation_id: uuid.UUID, message_id: uuid.UUID, rating: int, comment: str | None
    ) -> None:
        user = self._current.current()
        async with self._deps.uow(user.tenant_id) as uow:
            conversation = await load_owned(uow, conversation_id, user)
            message = await uow.messages.get(message_id)
            if message is None:
                raise MessageNotFound(str(message_id))
            feedback = conversation.rate(message, rating, comment)
            await uow.feedback.upsert(feedback)
            await uow.commit()
