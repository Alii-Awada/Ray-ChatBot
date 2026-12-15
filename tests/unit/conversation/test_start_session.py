"""StartSession: tenant from widget key + origin only; new visitor, first conversation, token."""

from __future__ import annotations

import pytest

from application.conversation.sessions import StartSession
from application.shared.request_context import tenant_id_var
from application.tenancy.rate_limit import ClientAddress, RateLimited, ThrottleRequests
from application.tenancy.sessions import SessionForbidden
from application.tenancy.tenant_registry import TenantRegistry
from infrastructure.shared.rate_limiter import InMemoryRateLimiter
from infrastructure.tenancy.session_tokens import SessionIssuer
from tests.support.factories import make_manifest
from tests.support.memory import FakeCompletion, MemoryDB, make_deps

A = make_manifest("acme-store", limits={"requests_per_minute_per_ip": 3})
B = make_manifest("beta-shop")
CLIENT = ClientAddress("203.0.113.7")


def _uc(db: MemoryDB) -> tuple[StartSession, SessionIssuer]:
    tokens = SessionIssuer("s" * 48, 600)
    deps = make_deps(db, FakeCompletion(), A, B)
    tenants = TenantRegistry({A.tenant_id: A, B.tenant_id: B})
    throttle = ThrottleRequests(tenants, InMemoryRateLimiter())
    return StartSession(deps, tenants, tokens, throttle), tokens


async def test_start_session_creates_visitor_conversation_and_token() -> None:
    db = MemoryDB()
    uc, tokens = _uc(db)
    started = await uc.execute(A.widget_key, A.allowed_origins[0].upper() + "/", CLIENT)
    assert started.manifest is A and tenant_id_var.get() == "acme-store"
    claims = tokens.verify(started.token)
    assert claims.tenant_id == "acme-store" and claims.origin == A.allowed_origins[0]
    assert claims.conversation_id == started.conversation_id
    assert claims.user_id == started.user.id and started.expires_in == 600
    stored = db.conversations[started.conversation_id]
    assert stored.user_id == started.user.id and stored.tenant_id == "acme-store"

    again = await uc.execute(A.widget_key, A.allowed_origins[0], CLIENT)
    assert again.user.id != started.user.id  # every session is a new anonymous visitor


async def test_sessions_are_rate_limited_per_tenant_and_client() -> None:
    db = MemoryDB()
    uc, _ = _uc(db)
    for _ in range(3):
        await uc.execute(A.widget_key, A.allowed_origins[0], CLIENT)
    with pytest.raises(RateLimited):
        await uc.execute(A.widget_key, A.allowed_origins[0], CLIENT)
    assert len(db.conversations) == 3  # nothing is created once limited
    await uc.execute(A.widget_key, A.allowed_origins[0], ClientAddress("198.51.100.1"))


@pytest.mark.parametrize(
    ("key", "origin"),
    [
        ("pk_unknown", A.allowed_origins[0]),
        (A.widget_key, None),
        (A.widget_key, "https://evil.example"),
        (A.widget_key, B.allowed_origins[0]),  # another tenant's origin
    ],
)
async def test_unknown_keys_and_foreign_origins_are_refused(key: str, origin: str | None) -> None:
    db = MemoryDB()
    uc, _ = _uc(db)
    with pytest.raises(SessionForbidden):
        await uc.execute(key, origin, CLIENT)
    assert db.conversations == {}
