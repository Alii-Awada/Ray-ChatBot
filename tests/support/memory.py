"""In-memory adapters for the conversation ports, for fast use-case tests.

The unit of work works on copies and only publishes them on ``commit``, so tests see
the same all-or-nothing behaviour as the Postgres implementation.
"""

from __future__ import annotations

import copy
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Any

from application.conversation.ports import ConversationDeps, TurnEvent
from domain.conversation.conversation import Conversation, Message
from domain.conversation.events import DomainEvent
from domain.conversation.history import HistoryTurn
from domain.conversation.values import (
    ChatbotConfiguration,
    Feedback,
    MessageStatus,
    TokenUsage,
    User,
)
from domain.skills.contract import OrderSnapshot
from domain.tenancy.manifest import TenantManifest


class MemoryDB:
    def __init__(self) -> None:
        self.conversations: dict[uuid.UUID, Conversation] = {}
        self.messages: dict[uuid.UUID, Message] = {}
        self.feedback: dict[uuid.UUID, Feedback] = {}
        self.commits = 0
        self.fail_next_commit = False


class _Conversations:
    def __init__(self, data: dict[uuid.UUID, Conversation], tenant: str) -> None:
        self._data, self._tenant = data, tenant

    async def get(self, conversation_id: uuid.UUID, *, lock: bool = False) -> Conversation | None:
        c = self._data.get(conversation_id)
        return c if c is not None and c.tenant_id == self._tenant else None

    async def add(self, conversation: Conversation) -> None:
        assert conversation.tenant_id == self._tenant
        self._data[conversation.id] = conversation

    async def save(self, conversation: Conversation) -> None:
        self._data[conversation.id] = conversation

    async def delete(self, conversation_id: uuid.UUID) -> None:
        self._data.pop(conversation_id, None)

    async def list_for_user(self, user_id: uuid.UUID, *, limit: int) -> list[Conversation]:
        mine = [
            c for c in self._data.values() if c.tenant_id == self._tenant and c.user_id == user_id
        ]
        return sorted(mine, key=lambda c: c.updated_at, reverse=True)[:limit]


class _Messages:
    def __init__(
        self,
        data: dict[uuid.UUID, Message],
        conversations: dict[uuid.UUID, Conversation],
        tenant: str,
    ) -> None:
        self._data, self._conversations, self._tenant = data, conversations, tenant

    def _visible(self, m: Message) -> bool:
        c = self._conversations.get(m.conversation_id)
        return c is not None and c.tenant_id == self._tenant

    async def add(self, message: Message) -> None:
        clash = [
            m
            for m in self._data.values()
            if m.conversation_id == message.conversation_id and m.seq == message.seq
        ]
        assert not clash, "duplicate (conversation_id, seq)"
        self._data[message.id] = message

    async def save(self, message: Message) -> None:
        self._data[message.id] = message

    async def get(self, message_id: uuid.UUID) -> Message | None:
        m = self._data.get(message_id)
        return m if m is not None and self._visible(m) else None

    async def recent(
        self,
        conversation_id: uuid.UUID,
        *,
        limit: int,
        before_seq: int | None = None,
        status: MessageStatus | None = None,
    ) -> list[Message]:
        found = sorted(
            (
                m
                for m in self._data.values()
                if m.conversation_id == conversation_id
                and self._visible(m)
                and (before_seq is None or m.seq < before_seq)
                and (status is None or m.status is status)
            ),
            key=lambda m: m.seq,
        )
        return found[-limit:] if limit > 0 else []


class _Feedback:
    def __init__(self, data: dict[uuid.UUID, Feedback]) -> None:
        self._data = data

    async def upsert(self, feedback: Feedback) -> None:
        self._data[feedback.message_id] = feedback


class MemoryUnitOfWork:
    def __init__(self, db: MemoryDB, tenant_id: str) -> None:
        self._db, self._tenant = db, tenant_id

    async def __aenter__(self) -> MemoryUnitOfWork:
        self._conv = copy.deepcopy(self._db.conversations)
        self._msgs = dict(self._db.messages)
        self._fb = dict(self._db.feedback)
        self.conversations = _Conversations(self._conv, self._tenant)
        self.messages = _Messages(self._msgs, self._conv, self._tenant)
        self.feedback = _Feedback(self._fb)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        if self._db.fail_next_commit:
            self._db.fail_next_commit = False
            raise ConnectionError("database went away")
        stored = copy.deepcopy(self._conv)
        for c in stored.values():  # pending events stay with the use case's objects
            c.pull_events()
        self._db.conversations = stored
        self._db.messages = dict(self._msgs)
        self._db.feedback = dict(self._fb)
        self._db.commits += 1


class FakeCompletion:
    """Yields scripted ``TurnEvent``s; an exception in the script is raised at that point."""

    def __init__(self, *script: TurnEvent | BaseException) -> None:
        self.script: list[TurnEvent | BaseException] = list(script)
        self.calls: list[tuple[list[HistoryTurn], str]] = []
        self.orders: list[OrderSnapshot | None] = []

    async def run_turn(
        self,
        manifest: TenantManifest,
        history: list[HistoryTurn],
        user_message: str,
        *,
        order: OrderSnapshot | None = None,
    ) -> AsyncIterator[TurnEvent]:
        self.calls.append((list(history), user_message))
        self.orders.append(order)
        for step in self.script:
            if isinstance(step, BaseException):
                raise step
            yield step


class FakeTokenUsage:
    def __init__(self, fail: bool = False) -> None:
        self.records: list[tuple[str, uuid.UUID, uuid.UUID, TokenUsage]] = []
        self.fail = fail

    async def record(
        self, tenant_id: str, conversation_id: uuid.UUID, message_id: uuid.UUID, usage: TokenUsage
    ) -> None:
        if self.fail:
            raise ConnectionError("usage store down")
        self.records.append((tenant_id, conversation_id, message_id, usage))


class FakeEvents:
    def __init__(self) -> None:
        self.published: list[DomainEvent] = []

    async def publish(self, events: Sequence[DomainEvent]) -> None:
        self.published.extend(events)

    def names(self) -> list[str]:
        return [e.name for e in self.published]


class FakeCatalog:
    def __init__(self, *manifests: TenantManifest) -> None:
        self._by_id = {m.tenant_id: m for m in manifests}

    def get(self, tenant_id: str) -> TenantManifest:
        return self._by_id[tenant_id]


class TickingClock:
    """Each call is one second later than the previous one."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


class StaticUser:
    def __init__(self, user: User) -> None:
        self.user = user

    def current(self) -> User:
        return self.user


def make_deps(
    db: MemoryDB,
    completion: Any,
    *manifests: TenantManifest,
    token_usage: FakeTokenUsage | None = None,
    events: FakeEvents | None = None,
    config: ChatbotConfiguration | None = None,
) -> ConversationDeps:
    return ConversationDeps(
        uow=lambda tenant_id: MemoryUnitOfWork(db, tenant_id),
        catalog=FakeCatalog(*manifests),
        completion=completion,
        token_usage=token_usage or FakeTokenUsage(),
        events=events or FakeEvents(),
        config=config or ChatbotConfiguration(history_turns=3, max_message_chars=200),
        clock=TickingClock(),
    )
