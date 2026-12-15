"""Session authentication: a token is valid only on the origin it was issued for, and only
while its tenant still allows that origin.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from application.tenancy.tenant_registry import TenantRegistry, TenantResolutionError
from domain.tenancy.manifest import normalize_origin
from domain.tenancy.session import SessionError, SessionTokenService


class SessionUnauthorized(PermissionError):
    """No usable session: missing, forged, expired, or its tenant is gone (HTTP 401)."""


class SessionForbidden(PermissionError):
    """A valid session used from the wrong origin, or a widget not allowed there (HTTP 403)."""


@dataclass(frozen=True)
class AuthenticatedSession:
    """What the delivery layer learns about an authenticated widget request."""

    tenant_id: str
    conversation_id: uuid.UUID
    user_id: uuid.UUID  # the anonymous visitor who owns the session's conversations


class AuthenticateSession:
    def __init__(self, tenants: TenantRegistry, tokens: SessionTokenService) -> None:
        self._tenants, self._tokens = tenants, tokens

    def execute(self, authorization: str | None, origin: str | None) -> AuthenticatedSession:
        """Check an ``Authorization: Bearer`` header value against the request origin."""
        if not authorization or not authorization.lower().startswith("bearer "):
            raise SessionUnauthorized("missing session token")
        try:
            claims = self._tokens.verify(authorization[7:].strip())
        except SessionError as exc:
            raise SessionUnauthorized("invalid or expired session") from exc
        if normalize_origin(origin) != claims.origin:
            raise SessionForbidden("origin mismatch")
        try:
            manifest = self._tenants.get(claims.tenant_id)
        except TenantResolutionError as exc:
            raise SessionUnauthorized("invalid session") from exc
        if claims.origin not in manifest.allowed_origins:
            raise SessionForbidden("origin no longer allowed")
        return AuthenticatedSession(claims.tenant_id, claims.conversation_id, claims.user_id)
