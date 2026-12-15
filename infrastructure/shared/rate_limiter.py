"""In-memory, per-process sliding-window adapter for the ``RateLimiter`` port.

Phase 1 runs a single API instance, so in-memory state is enough. With more than one
replica this must become a Redis adapter (same port), otherwise each replica allows the
full limit.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque


class InMemoryRateLimiter:
    def __init__(self, window_s: float = 60.0, max_keys: int = 100_000) -> None:
        self._window = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._max_keys = max_keys

    def allow(self, key: str, limit: int, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if len(self._hits) > self._max_keys:
            self._evict(now)
        hits = self._hits[key]
        while hits and now - hits[0] >= self._window:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True

    def _evict(self, now: float) -> None:
        stale = [k for k, q in self._hits.items() if not q or now - q[-1] >= self._window]
        for key in stale:
            del self._hits[key]
