"""Shared test fixtures.

DB tests need PostgreSQL 16 + pgvector:
  TEST_DATABASE_URL      owner/superuser DSN (creates schema, truncates tables)
  TEST_APP_DATABASE_URL  DSN of a NON-superuser role (RLS applies to it)
They are skipped when TEST_DATABASE_URL is unset.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

import asyncpg
import pytest
import pytest_asyncio

from infrastructure.shared.database import TENANT_TABLES
from tests.support.factories import TEST_EMBED_DIM, HashEmbedder

_TABLES = ", ".join(TENANT_TABLES)


@pytest.fixture
def embedder() -> HashEmbedder:
    return HashEmbedder()


@pytest.fixture(scope="session")
def owner_dsn() -> str:
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("TEST_DATABASE_URL not set")
    return dsn


@pytest.fixture(scope="session")
def app_dsn(owner_dsn: str) -> str:
    return os.environ.get("TEST_APP_DATABASE_URL", owner_dsn)


async def _ensure_database(dsn: str) -> None:
    """Create the test database if missing.

    infra/db/init.sh creates it, but only when the Postgres volume is first initialised, so a
    volume made by an older version of the project doesn't have it.
    """
    try:
        conn = await asyncpg.connect(dsn)
    except asyncpg.InvalidCatalogNameError:
        parts = urlsplit(dsn)
        admin = await asyncpg.connect(urlunsplit(parts._replace(path="/postgres")))
        try:
            name = unquote(parts.path.lstrip("/"))
            await admin.execute(
                await admin.fetchval("SELECT format('CREATE DATABASE %I', $1::text)", name)
            )
        finally:
            await admin.close()
    else:
        await conn.close()


@pytest_asyncio.fixture(scope="session")
async def schema(owner_dsn: str) -> str:
    from infrastructure.shared.database import apply_schema

    await _ensure_database(owner_dsn)
    conn = await asyncpg.connect(owner_dsn)
    try:
        # Tests own this database: rebuild so the vector dimension matches TEST_EMBED_DIM.
        await conn.execute(f"DROP TABLE IF EXISTS {_TABLES} CASCADE")
        role = await conn.fetchval("SELECT rolname FROM pg_roles WHERE rolname = 'chatbot_app'")
    finally:
        await conn.close()
    await apply_schema(owner_dsn, TEST_EMBED_DIM, role)
    return owner_dsn


@pytest_asyncio.fixture
async def db(schema: str, app_dsn: str) -> AsyncIterator[Any]:
    from infrastructure.shared.database import Database

    conn = await asyncpg.connect(schema)
    try:
        await conn.execute(f"TRUNCATE {_TABLES} CASCADE")
    finally:
        await conn.close()
    database = Database(app_dsn, max_size=4)
    await database.connect()
    try:
        yield database
    finally:
        await database.close()
