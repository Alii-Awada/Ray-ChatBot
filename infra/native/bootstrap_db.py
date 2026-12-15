"""Prepare a Postgres installed on this PC (no Docker) for the chatbot platform.

Does what infra/db/init.sh does for the Docker database, idempotently:
  * checks the connecting user is a superuser and pgvector is installed,
  * creates (or updates the password of) the NON-superuser ``chatbot_app`` role,
    so row-level security applies to the application,
  * creates the ``chatbot`` and ``chatbot_test`` databases.

Used by ``chatbot.ps1 native``. Settings come from environment variables:
  PG_ADMIN_URL     superuser DSN (any database, e.g. .../postgres)
  APP_DB_PASSWORD  password to set for chatbot_app
"""

from __future__ import annotations

import asyncio
import os
import sys

import asyncpg

APP_ROLE = "chatbot_app"
DATABASES = ("chatbot", "chatbot_test")


def fail(message: str) -> int:
    print(f"ERROR: {message}", file=sys.stderr)
    return 1


async def bootstrap(admin_url: str, app_password: str) -> int:
    try:
        conn = await asyncpg.connect(admin_url, timeout=10)
    except (OSError, asyncpg.PostgresError) as exc:
        return fail(
            f"cannot connect to Postgres ({exc}). Is it running, and are "
            "NATIVE_PG_HOST/PORT/USER/PASSWORD in .env correct?"
        )
    try:
        if not await conn.fetchval("SELECT rolsuper FROM pg_roles WHERE rolname = current_user"):
            return fail("NATIVE_PG_USER must be a superuser (it creates the vector extension).")
        if not await conn.fetchval("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'"):
            return fail(
                "the pgvector extension is not installed in this Postgres. "
                "See docs/LOCAL-WINDOWS.md, section 'Run without Docker'."
            )

        existing = await conn.fetchrow("SELECT rolsuper FROM pg_roles WHERE rolname = $1", APP_ROLE)
        if existing and existing["rolsuper"]:
            return fail(f"role {APP_ROLE} is a superuser, so row-level security would not apply.")
        verb = "ALTER" if existing else "CREATE"
        # DDL can't take bind parameters: let the server quote the identifier and literal.
        ddl = await conn.fetchval(
            "SELECT format('%s ROLE %I LOGIN PASSWORD %L', $1::text, $2::text, $3::text)",
            verb,
            APP_ROLE,
            app_password,
        )
        await conn.execute(ddl)
        print(f"role {APP_ROLE} ready")

        for name in DATABASES:
            if await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name):
                continue
            await conn.execute(
                await conn.fetchval("SELECT format('CREATE DATABASE %I', $1::text)", name)
            )
            print(f"created database {name}")
    finally:
        await conn.close()
    return 0


def main() -> int:
    admin_url = os.environ.get("PG_ADMIN_URL")
    app_password = os.environ.get("APP_DB_PASSWORD")
    if not admin_url or not app_password:
        return fail("PG_ADMIN_URL and APP_DB_PASSWORD must be set.")
    return asyncio.run(bootstrap(admin_url, app_password))


if __name__ == "__main__":
    sys.exit(main())
