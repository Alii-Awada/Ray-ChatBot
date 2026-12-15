"""Readiness: is every dependency the service needs reachable right now?"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping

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
