"""Rate-limiting port: a counter store the application asks whether a key may proceed."""

from __future__ import annotations

from typing import Protocol


class RateLimiter(Protocol):
    def allow(self, key: str, limit: int) -> bool:
        """Record one hit for ``key``; ``False`` once it has ``limit`` hits in the window."""
        ...
