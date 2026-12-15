"""``SessionTokenService`` adapter: short-lived HS256 JWTs signed with SESSION_SECRET."""

from __future__ import annotations

import time
import uuid

import jwt

from domain.tenancy.session import MIN_SECRET_CHARS, SessionClaims, SessionError

__all__ = ["SessionClaims", "SessionError", "SessionIssuer"]

_AUDIENCE = "chat-api"
_ISSUER = "chatbot-platform"


class SessionIssuer:
    """JWT implementation of ``domain.tenancy.session.SessionTokenService``."""

    def __init__(self, secret: str, ttl_s: int) -> None:
        if len(secret) < MIN_SECRET_CHARS:
            raise ValueError(f"session secret must be at least {MIN_SECRET_CHARS} characters")
        self._secret = secret
        self._ttl = ttl_s

    @property
    def ttl_s(self) -> int:
        return self._ttl

    def issue(self, claims: SessionClaims) -> str:
        now = int(time.time())
        payload = {
            "iss": _ISSUER,
            "aud": _AUDIENCE,
            "iat": now,
            "exp": now + self._ttl,
            "tid": claims.tenant_id,
            "sid": str(claims.conversation_id),
            "org": claims.origin,
            "mv": claims.manifest_version,
            "uid": str(claims.user_id),
        }
        return jwt.encode(payload, self._secret, algorithm="HS256")

    def verify(self, token: str) -> SessionClaims:
        try:
            data = jwt.decode(
                token,
                self._secret,
                algorithms=["HS256"],
                audience=_AUDIENCE,
                issuer=_ISSUER,
                options={"require": ["exp", "iat", "tid", "sid", "org", "mv", "uid"]},
            )
            return SessionClaims(
                tenant_id=str(data["tid"]),
                conversation_id=uuid.UUID(str(data["sid"])),
                origin=str(data["org"]),
                manifest_version=int(data["mv"]),
                user_id=uuid.UUID(str(data["uid"])),
            )
        except (jwt.PyJWTError, ValueError, KeyError) as exc:
            raise SessionError("invalid or expired session") from exc
