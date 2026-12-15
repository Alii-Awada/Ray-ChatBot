"""Postgres conversation, message and feedback store.

Sections:

- event_log: Publishes domain events to the structured log.
- pg_repositories: PostgreSQL repositories for the conversation context.
- pg_token_usage: Records token usage per assistant reply (input for Phase 2 quota enforcement).
- pg_unit_of_work: PostgreSQL unit of work: one tenant-scoped transaction shared by the
  repositories.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import uuid
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from enum import Enum
from types import TracebackType
from typing import Any

import asyncpg

from domain.conversation import (
    CitationRef,
    Conversation,
    ConversationStatus,
    DomainEvent,
    Feedback,
    Message,
    MessageStatus,
    Role,
    TokenUsage,
)
from infrastructure.shared import Database, TenantTransaction

# ---- event_log ---------------------------------------------------------------------------------
# A queue-backed publisher (Phase 2, Arq/Redis) can replace this without touching the
# use cases: they only see the ``DomainEventPublisher`` port.

logger = logging.getLogger("domain_events")


def _plain(value: object) -> object:
    if isinstance(value, uuid.UUID | datetime):
        return value.isoformat() if isinstance(value, datetime) else str(value)
    if isinstance(value, Enum):
        return value.value
    return value


class LoggingEventPublisher:
    async def publish(self, events: Sequence[DomainEvent]) -> None:
        for event in events:
            fields = {f.name: _plain(getattr(event, f.name)) for f in dataclasses.fields(event)}
            fields.pop("tenant_id", None)  # already on every log line via tenant_id_var
            logger.info(event.name, extra={"event": fields})


# ---- pg_repositories ---------------------------------------------------------------------------
# Each repository is bound to one connection inside a tenant transaction (RLS) and also
# filters by ``tenant_id`` explicitly in every statement.

_CONVERSATION_COLUMNS = (
    "id, tenant_id, user_id, manifest_version, status, last_seq, created_at, updated_at"
)
_GET_CONVERSATION = (
    f"SELECT {_CONVERSATION_COLUMNS} FROM conversations WHERE tenant_id = $1 AND id = $2"  # noqa: S608
)
_MESSAGE_COLUMNS = (
    "id, conversation_id, seq, role, content, status, citations, grounded, model, created_at"
)


def _conversation(row: asyncpg.Record) -> Conversation:
    return Conversation(
        id=row["id"],
        tenant_id=row["tenant_id"],
        user_id=row["user_id"],
        manifest_version=row["manifest_version"],
        status=ConversationStatus(row["status"]),
        last_seq=row["last_seq"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _message(row: asyncpg.Record) -> Message:
    raw: Any = row["citations"]
    citations = json.loads(raw) if isinstance(raw, str) else (raw or [])
    return Message(
        id=row["id"],
        conversation_id=row["conversation_id"],
        seq=row["seq"],
        role=Role(row["role"]),
        content=row["content"],
        status=MessageStatus(row["status"]),
        citations=tuple(
            CitationRef(int(c["n"]), str(c["title"]), str(c["url"])) for c in citations
        ),
        grounded=row["grounded"],
        model=row["model"],
        created_at=row["created_at"],
    )


class PgConversationRepository:
    def __init__(self, conn: asyncpg.Connection, tenant_id: str) -> None:
        self._conn = conn
        self._tenant = tenant_id

    async def get(self, conversation_id: uuid.UUID, *, lock: bool = False) -> Conversation | None:
        query = _GET_CONVERSATION + (" FOR UPDATE" if lock else "")
        row = await self._conn.fetchrow(query, self._tenant, conversation_id)
        return _conversation(row) if row else None

    async def add(self, conversation: Conversation) -> None:
        if conversation.tenant_id != self._tenant:
            raise ValueError("conversation belongs to another tenant")
        await self._conn.execute(
            """
            INSERT INTO conversations (id, tenant_id, user_id, manifest_version, status,
                                       last_seq, created_at, updated_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            """,
            conversation.id,
            self._tenant,
            conversation.user_id,
            conversation.manifest_version,
            conversation.status.value,
            conversation.last_seq,
            conversation.created_at,
            conversation.updated_at,
        )

    async def save(self, conversation: Conversation) -> None:
        await self._conn.execute(
            """
            UPDATE conversations
               SET status = $3, last_seq = $4, updated_at = $5,
                   archived_at = CASE WHEN $3 = 'archived' THEN coalesce(archived_at, $5) END
             WHERE tenant_id = $1 AND id = $2
            """,
            self._tenant,
            conversation.id,
            conversation.status.value,
            conversation.last_seq,
            conversation.updated_at,
        )

    async def delete(self, conversation_id: uuid.UUID) -> None:
        # Messages and their feedback go with it (ON DELETE CASCADE).
        await self._conn.execute(
            "DELETE FROM conversations WHERE tenant_id = $1 AND id = $2",
            self._tenant,
            conversation_id,
        )

    async def list_for_user(self, user_id: uuid.UUID, *, limit: int) -> list[Conversation]:
        rows = await self._conn.fetch(
            f"""
            SELECT {_CONVERSATION_COLUMNS} FROM conversations
             WHERE tenant_id = $1 AND user_id = $2
             ORDER BY updated_at DESC, id LIMIT $3
            """,  # noqa: S608 (constant column list, values are bound)
            self._tenant,
            user_id,
            limit,
        )
        return [_conversation(r) for r in rows]


class PgMessageRepository:
    def __init__(self, conn: asyncpg.Connection, tenant_id: str) -> None:
        self._conn = conn
        self._tenant = tenant_id

    async def add(self, message: Message) -> None:
        await self._conn.execute(
            """
            INSERT INTO messages (id, tenant_id, conversation_id, seq, role, content, status,
                                  citations, grounded, model, created_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9, $10, $11)
            """,
            message.id,
            self._tenant,
            message.conversation_id,
            message.seq,
            message.role.value,
            message.content,
            message.status.value,
            json.dumps([{"n": c.n, "title": c.title, "url": c.url} for c in message.citations]),
            message.grounded,
            message.model,
            message.created_at,
        )

    async def save(self, message: Message) -> None:
        await self._conn.execute(
            "UPDATE messages SET status = $3 WHERE tenant_id = $1 AND id = $2",
            self._tenant,
            message.id,
            message.status.value,
        )

    async def get(self, message_id: uuid.UUID) -> Message | None:
        row = await self._conn.fetchrow(
            f"SELECT {_MESSAGE_COLUMNS} FROM messages WHERE tenant_id = $1 AND id = $2",  # noqa: S608
            self._tenant,
            message_id,
        )
        return _message(row) if row else None

    async def recent(
        self,
        conversation_id: uuid.UUID,
        *,
        limit: int,
        before_seq: int | None = None,
        status: MessageStatus | None = None,
    ) -> list[Message]:
        if limit <= 0:
            return []
        rows = await self._conn.fetch(
            f"""
            SELECT {_MESSAGE_COLUMNS} FROM messages
             WHERE tenant_id = $1 AND conversation_id = $2
               AND ($3::int IS NULL OR seq < $3)
               AND ($4::text IS NULL OR status = $4)
             ORDER BY seq DESC LIMIT $5
            """,  # noqa: S608 (constant column list, values are bound)
            self._tenant,
            conversation_id,
            before_seq,
            status.value if status else None,
            limit,
        )
        return [_message(r) for r in reversed(rows)]


class PgFeedbackRepository:
    def __init__(self, conn: asyncpg.Connection, tenant_id: str) -> None:
        self._conn = conn
        self._tenant = tenant_id

    async def upsert(self, feedback: Feedback) -> None:
        await self._conn.execute(
            """
            INSERT INTO feedback (tenant_id, message_id, rating, comment)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (message_id) DO UPDATE
               SET rating = EXCLUDED.rating, comment = EXCLUDED.comment, created_at = now()
            """,
            self._tenant,
            feedback.message_id,
            feedback.rating,
            feedback.comment,
        )


# ---- pg_token_usage ----------------------------------------------------------------------------
class PgTokenUsageService:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def record(
        self,
        tenant_id: str,
        conversation_id: uuid.UUID,
        message_id: uuid.UUID,
        usage: TokenUsage,
    ) -> None:
        async with self._db.tenant_tx(tenant_id) as conn:
            await conn.execute(
                """
                INSERT INTO token_usage (tenant_id, conversation_id, message_id, model,
                                         prompt_tokens, completion_tokens)
                VALUES ($1, $2, $3, $4, $5, $6)
                """,
                tenant_id,
                conversation_id,
                message_id,
                usage.model,
                usage.prompt_tokens,
                usage.completion_tokens,
            )


# ---- pg_unit_of_work ---------------------------------------------------------------------------
class PgUnitOfWork:
    conversations: PgConversationRepository
    messages: PgMessageRepository
    feedback: PgFeedbackRepository

    def __init__(self, db: Database, tenant_id: str) -> None:
        self._db = db
        self._tenant = tenant_id
        self._cm: AbstractAsyncContextManager[TenantTransaction] | None = None
        self._tx: TenantTransaction | None = None

    async def __aenter__(self) -> PgUnitOfWork:
        self._cm = self._db.tenant_transaction(self._tenant)
        self._tx = await self._cm.__aenter__()
        conn = self._tx.conn
        self.conversations = PgConversationRepository(conn, self._tenant)
        self.messages = PgMessageRepository(conn, self._tenant)
        self.feedback = PgFeedbackRepository(conn, self._tenant)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._cm is not None:
            cm, self._cm, self._tx = self._cm, None, None
            await cm.__aexit__(exc_type, exc, tb)  # rolls back anything not committed

    async def commit(self) -> None:
        if self._tx is None:
            raise RuntimeError("unit of work is not active")
        await self._tx.commit()


class PgUnitOfWorkFactory:
    def __init__(self, db: Database) -> None:
        self._db = db

    def __call__(self, tenant_id: str) -> PgUnitOfWork:
        return PgUnitOfWork(self._db, tenant_id)
