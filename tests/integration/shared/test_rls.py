"""Row-level security on every tenant table, checked against real Postgres as the app role.

Queries also filter by tenant explicitly; these tests take that filter away and show that
RLS alone still keeps every tenant's rows invisible and untouchable to the others.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from infrastructure.shared.database import TENANT_TABLES
from tests.support.factories import TEST_EMBED_DIM

pytestmark = pytest.mark.db

TENANTS = ("tenant-a", "tenant-b")


async def _seed(conn: asyncpg.Connection, tenant: str) -> None:
    """One row in every tenant table, written as the tenant (RLS ``WITH CHECK`` applies)."""
    async with conn.transaction():
        await conn.execute("SELECT set_config('app.tenant_id', $1, true)", tenant)
        doc = await conn.fetchval(
            "INSERT INTO documents (tenant_id, url, content_hash) VALUES ($1, $2, 'h') "
            "RETURNING id",
            tenant,
            f"https://{tenant}.example/",
        )
        vector = "[" + ",".join(["0.1"] * TEST_EMBED_DIM) + "]"
        await conn.execute(
            "INSERT INTO chunks (tenant_id, document_id, chunk_index, url, content, "
            "content_hash, embedding, embedding_model) "
            "VALUES ($1, $2, 0, $3, 'text', 'h', $4::vector, 'm')",
            tenant,
            doc,
            f"https://{tenant}.example/",
            vector,
        )
        conversation = uuid.uuid4()
        await conn.execute(
            "INSERT INTO conversations (id, tenant_id, user_id, manifest_version) "
            "VALUES ($1, $2, $3, 1)",
            conversation,
            tenant,
            uuid.uuid4(),
        )
        message = await conn.fetchval(
            "INSERT INTO messages (tenant_id, conversation_id, seq, role, content) "
            "VALUES ($1, $2, 1, 'assistant', 'hi') RETURNING id",
            tenant,
            conversation,
        )
        await conn.execute(
            "INSERT INTO feedback (tenant_id, message_id, rating) VALUES ($1, $2, 1)",
            tenant,
            message,
        )
        await conn.execute(
            "INSERT INTO token_usage (tenant_id, conversation_id, message_id, model, "
            "prompt_tokens, completion_tokens) VALUES ($1, $2, $3, 'm', 1, 1)",
            tenant,
            conversation,
            message,
        )
        await conn.execute(
            "INSERT INTO catalog_items (tenant_id, sku, document_id, name, price, url) "
            "VALUES ($1, 'sku-1', $2, 'Pancakes', 9.50, $3)",
            tenant,
            doc,
            f"https://{tenant}.example/",
        )


@pytest_asyncio.fixture
async def app_conn(db: Any, app_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    """A raw connection as the app role, with one row per tenant in every tenant table."""
    conn = await asyncpg.connect(app_dsn)
    try:
        if await conn.fetchval("SELECT rolsuper FROM pg_roles WHERE rolname = current_user"):
            pytest.skip("RLS checks need TEST_APP_DATABASE_URL with a non-superuser role")
        for tenant in TENANTS:
            await _seed(conn, tenant)
        yield conn
    finally:
        await conn.close()


async def _count(conn: asyncpg.Connection, table: str, as_tenant: str | None) -> int:
    async with conn.transaction():
        if as_tenant is not None:
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", as_tenant)
        count: int = await conn.fetchval(f"SELECT count(*) FROM {table}")  # noqa: S608
        return count


@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_a_tenant_cannot_read_change_or_delete_another_tenants_rows(
    app_conn: asyncpg.Connection, table: str
) -> None:
    # Without a tenant, nothing is visible, even with no WHERE clause.
    assert await _count(app_conn, table, None) == 0
    assert await _count(app_conn, table, "tenant-a") == 1

    tx = app_conn.transaction()
    await tx.start()
    try:
        await app_conn.execute("SELECT set_config('app.tenant_id', 'tenant-a', true)")
        # Asking for tenant-b's rows explicitly finds none to read, update or delete.
        assert (
            await app_conn.fetchval(
                f"SELECT count(*) FROM {table} WHERE tenant_id = 'tenant-b'"  # noqa: S608
            )
            == 0
        )
        updated = await app_conn.execute(
            f"UPDATE {table} SET tenant_id = tenant_id WHERE tenant_id = 'tenant-b'"  # noqa: S608
        )
        deleted = await app_conn.execute(
            f"DELETE FROM {table} WHERE tenant_id = 'tenant-b'"  # noqa: S608
        )
        assert (updated, deleted) == ("UPDATE 0", "DELETE 0")
        # And its own rows cannot be handed over to tenant-b (WITH CHECK).
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app_conn.execute(f"UPDATE {table} SET tenant_id = 'tenant-b'")  # noqa: S608
    finally:
        await tx.rollback()

    assert await _count(app_conn, table, "tenant-b") == 1  # tenant-b's row is untouched


async def test_every_table_with_tenant_data_forces_the_isolation_policy(db: Any) -> None:
    async with db.pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
                   EXISTS (SELECT 1 FROM pg_policies p
                            WHERE p.tablename = c.relname AND p.policyname = 'tenant_isolation')
                   AS has_policy
              FROM pg_class c
              JOIN pg_namespace n ON n.oid = c.relnamespace
              JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id'
             WHERE n.nspname = current_schema() AND c.relkind = 'r'
            """
        )
    assert {r["relname"] for r in rows} == set(TENANT_TABLES)
    for r in rows:
        assert r["relrowsecurity"] and r["relforcerowsecurity"] and r["has_policy"], r["relname"]
