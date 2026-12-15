"""Per-tenant throttling use case over the in-memory rate-limiter adapter."""

from __future__ import annotations

from application.tenancy.rate_limit import ThrottleRequests, client_address
from application.tenancy.tenant_registry import TenantRegistry
from infrastructure.shared.rate_limiter import InMemoryRateLimiter
from tests.support.factories import make_manifest

A = make_manifest("acme-store")
B = make_manifest("other-store")


def _throttle() -> ThrottleRequests:
    return ThrottleRequests(TenantRegistry({A.tenant_id: A, B.tenant_id: B}), InMemoryRateLimiter())


def test_blocks_after_tenant_limit() -> None:
    throttle = _throttle()
    limit = A.limits.requests_per_minute_per_ip
    results = [throttle.allow("chat", A.tenant_id, "1.2.3.4") for _ in range(limit + 1)]
    assert results == [True] * limit + [False]


def test_counts_are_separate_per_tenant_bucket_and_client() -> None:
    throttle = _throttle()
    for _ in range(A.limits.requests_per_minute_per_ip):
        throttle.allow("chat", A.tenant_id, "1.2.3.4")
    assert not throttle.allow("chat", A.tenant_id, "1.2.3.4")
    assert throttle.allow("chat", B.tenant_id, "1.2.3.4")
    assert throttle.allow("session", A.tenant_id, "1.2.3.4")
    assert throttle.allow("chat", A.tenant_id, "5.6.7.8")


def test_forwarded_for_is_ignored_unless_proxies_are_trusted() -> None:
    throttle = _throttle()  # no trusted proxies
    for i in range(A.limits.requests_per_minute_per_ip):
        assert throttle.allow("chat", A.tenant_id, "10.0.0.1", f"203.0.113.{i}")
    assert not throttle.allow("chat", A.tenant_id, "10.0.0.1", "198.51.100.7")


def test_a_client_cannot_reset_its_limit_by_spoofing_forwarded_for() -> None:
    throttle = ThrottleRequests(
        TenantRegistry({A.tenant_id: A}), InMemoryRateLimiter(), trusted_proxy_hops=1
    )
    # The client sends any left part it likes; the load balancer appends the real address.
    for i in range(A.limits.requests_per_minute_per_ip):
        assert throttle.allow("chat", A.tenant_id, "10.0.0.1", f"1.1.1.{i}, 198.51.100.7")
    assert not throttle.allow("chat", A.tenant_id, "10.0.0.1", "9.9.9.9, 198.51.100.7")
    assert throttle.allow("chat", A.tenant_id, "10.0.0.1", "198.51.100.8")


def test_client_address_counts_trusted_hops_from_the_right() -> None:
    assert client_address("10.0.0.1", None, 1) == "10.0.0.1"
    assert client_address("10.0.0.1", "a, b, c", 0) == "10.0.0.1"
    assert client_address("10.0.0.1", "a, b, c", 1) == "c"
    assert client_address("10.0.0.1", "a, b, c", 2) == "b"
    assert client_address("10.0.0.1", "c", 3) == "c"  # fewer entries than proxies
    assert client_address("10.0.0.1", " , ", 1) == "10.0.0.1"
    assert client_address(None, None, 1) == "unknown"
