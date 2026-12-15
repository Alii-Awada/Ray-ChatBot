"""Per-tenant request throttling: each tenant's manifest sets its per-client limit."""

from __future__ import annotations

from dataclasses import dataclass

from application.shared.rate_limit import RateLimiter
from application.tenancy.tenant_registry import TenantRegistry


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
