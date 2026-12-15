"""PostgreSQL unit of work: one tenant-scoped transaction shared by the repositories."""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from types import TracebackType

from infrastructure.conversation.pg_repositories import (
    PgConversationRepository,
    PgFeedbackRepository,
    PgMessageRepository,
)
from infrastructure.shared.database import Database, TenantTransaction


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
