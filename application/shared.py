"""Cross-cutting application services: request context, readiness.

Sections:

- health: Readiness: is every dependency the service needs reachable right now?
- rate_limit: Rate-limiting port: a counter store the application asks whether a key may proceed.
- request_context: Per-request context (request id, tenant id), read by logging and set by the
  delivery layer.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from contextvars import ContextVar
from typing import Protocol

# ---- health ------------------------------------------------------------------------------------
logger = logging.getLogger("health")

Probe = Callable[[], Awaitable[bool]]


class CheckReadiness:
    """Runs named probes concurrently; a probe that raises counts as not ready."""

    def __init__(self, probes: Mapping[str, Probe]) -> None:
        self._probes = dict(probes)

    async def execute(self) -> dict[str, bool]:
        async def run(name: str, probe: Probe) -> bool:
            try:
                ready = bool(await probe())
            except Exception as exc:
                logger.warning("probe_failed", extra={"probe": name, "error": repr(exc)})
                return False
            if not ready:
                logger.warning("probe_not_ready", extra={"probe": name})
            return ready

        results = await asyncio.gather(*(run(n, p) for n, p in self._probes.items()))
        return dict(zip(self._probes, results, strict=True))


# ---- rate_limit --------------------------------------------------------------------------------
class RateLimiter(Protocol):
    def allow(self, key: str, limit: int) -> bool:
        """Record one hit for ``key``; ``False`` once it has ``limit`` hits in the window."""
        ...


# ---- request_context ---------------------------------------------------------------------------
# Context variables, so every log line written while handling a request carries them.

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
tenant_id_var: ContextVar[str] = ContextVar("tenant_id", default="-")


def begin_request(request_id: str) -> None:
    request_id_var.set(request_id)
    tenant_id_var.set("-")


def bind_tenant(tenant_id: str) -> None:
    tenant_id_var.set(tenant_id)


def current_request_id() -> str:
    return request_id_var.get()
