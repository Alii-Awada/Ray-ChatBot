"""Postgres access with tenant-scoped transactions (row-level security)."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.resources import files

import asyncpg
from asyncpg.transaction import Transaction
from pgvector.asyncpg import register_vector

logger = logging.getLogger("rag.db")

# Every table holding tenant data: each has RLS (schema.sql) and is granted to the app role.
TENANT_TABLES = (
    "documents",
    "chunks",
    "conversations",
    "messages",
    "feedback",
    "token_usage",
    "catalog_items",
)

_ROLE_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class TenantTransaction:
    """An open, tenant-scoped transaction whose outcome the caller decides."""

    def __init__(self, conn: asyncpg.Connection, tx: Transaction) -> None:
        self.conn = conn
        self._tx = tx
        self._done = False

    async def commit(self) -> None:
        if self._done:
            raise RuntimeError("transaction already finished")
        # Finished even if COMMIT fails: Postgres has ended the transaction either way,
        # and a rollback afterwards would raise its own error and hide the real one.
        self._done = True
        await self._tx.commit()

    async def rollback(self) -> None:
        if not self._done:
            self._done = True
            await self._tx.rollback()


class Database:
    """Owns an asyncpg pool. All tenant data access goes through ``tenant_tx``
    or ``tenant_transaction``."""

    def __init__(self, dsn: str, *, min_size: int = 1, max_size: int = 10) -> None:
        self._dsn = dsn
        self._min = min_size
        self._max = max_size
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        if self._pool is None:
            self._pool = await asyncpg.create_pool(
                self._dsn, min_size=self._min, max_size=self._max, init=register_vector
            )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("Database.connect() was not called")
        return self._pool

    @asynccontextmanager
    async def tenant_tx(self, tenant_id: str) -> AsyncIterator[asyncpg.Connection]:
        """A transaction in which RLS only exposes ``tenant_id``'s rows; commits on success.

        ``set_config(..., is_local => true)`` scopes the setting to this transaction,
        so a pooled connection never carries one tenant's id into another request.
        """
        async with self.tenant_transaction(tenant_id) as tx:
            yield tx.conn
            await tx.commit()  # only reached when the block did not raise

    @asynccontextmanager
    async def tenant_transaction(self, tenant_id: str) -> AsyncIterator[TenantTransaction]:
        """Like ``tenant_tx``, but nothing is kept unless the caller commits.

        Used by units of work: leaving the block without ``commit()`` (including on an
        exception) rolls everything back.
        """
        if not tenant_id:
            raise ValueError("tenant_id is required")
        async with self.pool.acquire() as conn:
            tx = conn.transaction()
            await tx.start()
            unit = TenantTransaction(conn, tx)
            try:
                await conn.execute("SELECT set_config('app.tenant_id', $1, true)", tenant_id)
                yield unit
            finally:
                await unit.rollback()

    async def ping(self, timeout_s: float = 2.0) -> bool:
        """Readiness probe; a pool that is exhausted or a server that hangs counts as down."""
        try:
            async with asyncio.timeout(timeout_s), self.pool.acquire() as conn:
                return bool(await conn.fetchval("SELECT 1"))
        except (OSError, TimeoutError, asyncpg.PostgresError):
            return False


def schema_sql(embedding_dim: int) -> str:
    if not 8 <= embedding_dim <= 4096:
        raise ValueError("embedding_dim out of range")
    text = files("infrastructure.shared").joinpath("schema.sql").read_text(encoding="utf-8")
    return text.replace("{dim}", str(int(embedding_dim)))


async def apply_schema(owner_dsn: str, embedding_dim: int, app_role: str | None = None) -> None:
    """Create tables/policies as the owner and grant DML to the (non-superuser) app role."""
    conn = await asyncpg.connect(owner_dsn)
    try:
        await conn.execute(schema_sql(embedding_dim))
        if app_role:
            if not _ROLE_RE.match(app_role):
                raise ValueError("invalid role name")
            tables = ", ".join(TENANT_TABLES)
            await conn.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tables} TO {app_role}")
        logger.info("schema_applied", extra={"embedding_dim": embedding_dim})
    finally:
        await conn.close()


class PgSchemaInstaller:
    """``SchemaInstaller``: applies ``schema.sql`` as the owner, grants DML to the app role."""

    def __init__(
        self, owner_dsn: str | None, embedding_dim: int, app_role: str | None = None
    ) -> None:
        self._owner_dsn, self._dim, self._app_role = owner_dsn, embedding_dim, app_role

    async def install(self) -> None:
        if not self._owner_dsn:
            # The app role cannot (and must not) create tables or RLS policies.
            raise ValueError("init-db needs DATABASE_OWNER_URL, the schema owner's DSN")
        await apply_schema(self._owner_dsn, self._dim, self._app_role)
