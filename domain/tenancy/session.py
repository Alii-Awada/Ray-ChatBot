"""Widget sessions: what a session token asserts, and the port that signs and checks it."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

MIN_SECRET_CHARS = 48
"""Shortest accepted session-signing secret (HS256: 48 random characters is ~288 bits)."""


class SessionError(PermissionError):
    """A session token is missing, forged, expired or malformed."""


@dataclass(frozen=True)
class SessionClaims:
    tenant_id: str
    conversation_id: uuid.UUID
    origin: str
    manifest_version: int
    user_id: uuid.UUID  # the anonymous visitor who owns the session's conversations


class SessionTokenService(Protocol):
    """Issues and verifies signed session tokens (JWT in infrastructure)."""

    @property
    def ttl_s(self) -> int: ...

    def issue(self, claims: SessionClaims) -> str: ...

    def verify(self, token: str) -> SessionClaims:
        """Return the claims, or raise ``SessionError``."""
        ...
