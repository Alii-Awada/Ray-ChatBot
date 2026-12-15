"""Tenant resolution from widget key and origin.

Sections:

- tenant_registry: Resolve the tenant server-side from the public widget key + the page origin.
- rate_limit: Per-tenant request throttling: each tenant's manifest sets its per-client limit.
- sessions: Session authentication: a token is valid only on the origin it was issued for, and only
  while its tenant still allows that origin.
"""

from __future__ import annotations

import hmac
import uuid
from dataclasses import dataclass

from application.shared import RateLimiter
from domain.tenancy import SessionError, SessionTokenService, TenantManifest, normalize_origin

# ---- tenant_registry ---------------------------------------------------------------------------
# The tenant is never taken from the request body.


class TenantResolutionError(PermissionError):
    pass


class TenantRegistry:
    def __init__(self, manifests: dict[str, TenantManifest]) -> None:
        if not manifests:
            raise ValueError("no tenant manifests loaded")
        self._by_id = dict(manifests)
        self._all_origins = {o for m in manifests.values() for o in m.allowed_origins}

    def get(self, tenant_id: str) -> TenantManifest:
        try:
            return self._by_id[tenant_id]
        except KeyError as exc:
            raise TenantResolutionError("unknown tenant") from exc

    def resolve(self, widget_key: str, origin: str | None) -> TenantManifest:
        norm = normalize_origin(origin)
        for manifest in self._by_id.values():
            # constant-time compare; the key is public but we avoid leaking which prefix matched
            if hmac.compare_digest(manifest.widget_key.encode(), widget_key.encode()):
                if norm is None or norm not in manifest.allowed_origins:
                    raise TenantResolutionError("origin not allowed for this widget key")
                return manifest
        raise TenantResolutionError("unknown widget key")

    def is_known_origin(self, origin: str | None) -> bool:
        norm = normalize_origin(origin)
        return norm is not None and norm in self._all_origins


# ---- rate_limit --------------------------------------------------------------------------------
class RateLimited(Exception):
    """The client sent more requests than its tenant allows (HTTP 429)."""


@dataclass(frozen=True)
class ClientAddress:
    """Where a request came from, as the transport saw it (no trust decision made yet)."""

    remote_addr: str | None
    forwarded_for: str | None = None


def client_address(remote_addr: str | None, forwarded_for: str | None, trusted_hops: int) -> str:
    """The address a request is counted against.

    ``X-Forwarded-For`` is only used behind ``trusted_hops`` proxies. Each proxy appends the
    address it received the request from, so the client is the ``trusted_hops``-th entry from
    the right: the one the outermost trusted proxy appended. Entries to its left were sent by
    the client itself and are never used, so spoofing them cannot reset a client's limit.
    """
    if trusted_hops > 0 and forwarded_for:
        entries = [e.strip() for e in forwarded_for.split(",") if e.strip()]
        if entries:
            return entries[max(len(entries) - trusted_hops, 0)]
    return remote_addr or "unknown"


class ThrottleRequests:
    def __init__(
        self, tenants: TenantRegistry, limiter: RateLimiter, *, trusted_proxy_hops: int = 0
    ) -> None:
        self._tenants, self._limiter = tenants, limiter
        self._trusted_hops = trusted_proxy_hops

    def allow(
        self,
        bucket: str,
        tenant_id: str,
        remote_addr: str | None,
        forwarded_for: str | None = None,
    ) -> bool:
        """Count one request from the client; ``False`` once the tenant's limit is reached."""
        client = client_address(remote_addr, forwarded_for, self._trusted_hops)
        limit = self._tenants.get(tenant_id).limits.requests_per_minute_per_ip
        return self._limiter.allow(f"{bucket}:{tenant_id}:{client}", limit)

    def check(self, bucket: str, tenant_id: str, client: ClientAddress) -> None:
        """Count one request; raises ``RateLimited`` once the tenant's limit is reached."""
        if not self.allow(bucket, tenant_id, client.remote_addr, client.forwarded_for):
            raise RateLimited(bucket)


# ---- sessions ----------------------------------------------------------------------------------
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
