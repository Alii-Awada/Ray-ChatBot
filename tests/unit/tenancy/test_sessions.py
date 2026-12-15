"""Session authentication use case: token validity, origin binding, tenant still allowing it."""

from __future__ import annotations

import uuid

import pytest

from application.tenancy.sessions import (
    AuthenticatedSession,
    AuthenticateSession,
    SessionForbidden,
    SessionUnauthorized,
)
from application.tenancy.tenant_registry import TenantRegistry
from domain.tenancy.session import SessionClaims
from infrastructure.tenancy.session_tokens import SessionIssuer
from tests.support.factories import make_manifest

A = make_manifest("acme-store")
ORIGIN = A.allowed_origins[0]


def _claims(tenant: str = "acme-store", origin: str = ORIGIN) -> SessionClaims:
    return SessionClaims(tenant, uuid.uuid4(), origin, 1, uuid.uuid4())


@pytest.fixture
def auth() -> tuple[AuthenticateSession, SessionIssuer]:
    tokens = SessionIssuer("s" * 48, 600)
    return AuthenticateSession(TenantRegistry({A.tenant_id: A}), tokens), tokens


def test_valid_token_on_its_origin(auth: tuple[AuthenticateSession, SessionIssuer]) -> None:
    uc, tokens = auth
    claims = _claims()
    assert uc.execute(f"Bearer {tokens.issue(claims)}", ORIGIN + "/") == AuthenticatedSession(
        claims.tenant_id, claims.conversation_id, claims.user_id
    )


@pytest.mark.parametrize("header", [None, "", "Basic abc", "Bearer not-a-jwt"])
def test_missing_or_garbage_token_is_unauthorized(
    auth: tuple[AuthenticateSession, SessionIssuer], header: str | None
) -> None:
    with pytest.raises(SessionUnauthorized):
        auth[0].execute(header, ORIGIN)


def test_forged_and_unknown_tenant_tokens_are_unauthorized(
    auth: tuple[AuthenticateSession, SessionIssuer],
) -> None:
    uc, tokens = auth
    forged = SessionIssuer("x" * 48, 600).issue(_claims())
    with pytest.raises(SessionUnauthorized):
        uc.execute(f"Bearer {forged}", ORIGIN)
    gone = tokens.issue(_claims(tenant="deleted-tenant"))
    with pytest.raises(SessionUnauthorized):
        uc.execute(f"Bearer {gone}", ORIGIN)


def test_token_is_bound_to_its_origin(auth: tuple[AuthenticateSession, SessionIssuer]) -> None:
    uc, tokens = auth
    token = tokens.issue(_claims())
    with pytest.raises(SessionForbidden):
        uc.execute(f"Bearer {token}", "https://evil.example")
    with pytest.raises(SessionForbidden):
        uc.execute(f"Bearer {token}", None)
    # An origin the tenant has since removed from its manifest.
    stale = tokens.issue(_claims(origin="https://old.acme-store.example"))
    with pytest.raises(SessionForbidden):
        uc.execute(f"Bearer {stale}", "https://old.acme-store.example")
