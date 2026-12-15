"""Postgres adapters of the conversation context: unit of work, repositories, token usage."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from domain.conversation.conversation import Conversation
from domain.conversation.values import CitationRef, MessageStatus, TokenUsage, User
from infrastructure.conversation.pg_token_usage import PgTokenUsageService
from infrastructure.conversation.pg_unit_of_work import PgUnitOfWorkFactory

pytestmark = pytest.mark.db

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ALICE = User(uuid.uuid4(), "tenant-a")


async def _store_exchange(uows: PgUnitOfWorkFactory, user: User = ALICE) -> Conversation:
    """A conversation with three question/answer pairs (seq 1..6), committed."""
    conversation = Conversation.start(user, manifest_version=1, now=T0)
    async with uows(user.tenant_id) as uow:
        await uow.conversations.add(conversation)
        for i in range(3):
            now = T0 + timedelta(minutes=i)
            question = conversation.post_user_message(f"question {i}", now=now)
            await uow.messages.add(question)
            reply = conversation.add_assistant_reply(
                question,
                f"answer {i} [1]",
                now=now,
                citations=(CitationRef(1, "Returns", "https://a.example/r"),),
                grounded=True,
                model="m",
            )
            await uow.messages.add(reply)
        await uow.conversations.save(conversation)
        await uow.commit()
    return conversation


async def test_nothing_is_kept_without_commit(db: Any) -> None:
    uows = PgUnitOfWorkFactory(db)
    conversation = Conversation.start(ALICE, manifest_version=1, now=T0)
    async with uows("tenant-a") as uow:
        await uow.conversations.add(conversation)  # no commit
    with pytest.raises(RuntimeError, match="boom"):
        async with uows("tenant-a") as uow:
            await uow.conversations.add(conversation)
            raise RuntimeError("boom")
    async with uows("tenant-a") as uow:
        assert await uow.conversations.get(conversation.id) is None


async def test_conversation_and_messages_round_trip(db: Any) -> None:
    uows = PgUnitOfWorkFactory(db)
    stored = await _store_exchange(uows)
    async with uows("tenant-a") as uow:
        loaded = await uow.conversations.get(stored.id)
        assert loaded is not None
        assert (loaded.user_id, loaded.last_seq, loaded.status) == (ALICE.id, 6, stored.status)
        messages = await uow.messages.recent(stored.id, limit=10)
    assert [m.seq for m in messages] == [1, 2, 3, 4, 5, 6]  # chronological
    reply = messages[1]
    assert reply.content == "answer 0 [1]" and reply.grounded is True and reply.model == "m"
    assert reply.citations == (CitationRef(1, "Returns", "https://a.example/r"),)


async def test_recent_pages_backwards_and_filters_by_status(db: Any) -> None:
    uows = PgUnitOfWorkFactory(db)
    conversation = await _store_exchange(uows)
    async with uows("tenant-a") as uow:
        assert [m.seq for m in await uow.messages.recent(conversation.id, limit=2)] == [5, 6]
        page = await uow.messages.recent(conversation.id, limit=2, before_seq=5)
        assert [m.seq for m in page] == [3, 4]  # strictly before the boundary
        assert await uow.messages.recent(conversation.id, limit=5, before_seq=1) == []
        assert await uow.messages.recent(conversation.id, limit=0) == []
        first = (await uow.messages.recent(conversation.id, limit=10))[0]
        loaded = await uow.conversations.get(conversation.id, lock=True)
        assert loaded is not None
        await uow.messages.save(loaded.mark_failed(first, now=T0 + timedelta(hours=1)))
        await uow.commit()
    async with uows("tenant-a") as uow:
        failed = await uow.messages.recent(conversation.id, limit=10, status=MessageStatus.FAILED)
        complete = await uow.messages.recent(
            conversation.id, limit=10, status=MessageStatus.COMPLETE
        )
    assert [m.seq for m in failed] == [1]
    assert [m.seq for m in complete] == [2, 3, 4, 5, 6]


async def test_list_for_user_is_newest_first_and_only_the_users_own(db: Any) -> None:
    uows = PgUnitOfWorkFactory(db)
    older = await _store_exchange(uows)
    newer = Conversation.start(ALICE, manifest_version=1, now=T0 + timedelta(days=1))
    bob = User(uuid.uuid4(), "tenant-a")
    other_tenant = User(ALICE.id, "tenant-b")  # same id, another tenant
    async with uows("tenant-a") as uow:
        await uow.conversations.add(newer)
        await uow.conversations.add(Conversation.start(bob, manifest_version=1, now=T0))
        await uow.commit()
    async with uows("tenant-b") as uow:
        await uow.conversations.add(Conversation.start(other_tenant, manifest_version=1, now=T0))
        await uow.commit()
    async with uows("tenant-a") as uow:
        listed = await uow.conversations.list_for_user(ALICE.id, limit=10)
        assert [c.id for c in listed] == [newer.id, older.id]
        assert [c.id for c in await uow.conversations.list_for_user(ALICE.id, limit=1)] == [
            newer.id
        ]


async def test_token_usage_is_recorded_for_the_tenant_only(db: Any) -> None:
    conversation_id, message_id = uuid.uuid4(), uuid.uuid4()
    await PgTokenUsageService(db).record(
        "tenant-a",
        conversation_id,
        message_id,
        TokenUsage("m", prompt_tokens=7, completion_tokens=3),
    )
    async with db.tenant_tx("tenant-a") as conn:
        row = await conn.fetchrow(
            "SELECT model, prompt_tokens, completion_tokens FROM token_usage WHERE message_id = $1",
            message_id,
        )
    assert tuple(row) == ("m", 7, 3)
    async with db.tenant_tx("tenant-b") as conn:
        assert await conn.fetchval("SELECT count(*) FROM token_usage") == 0
