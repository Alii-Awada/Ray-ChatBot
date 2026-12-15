"""YAML manifest loading and JWT session tokens.

Sections:

- manifest_loader: Load and validate manifests from YAML.
- session_tokens: ``SessionTokenService`` adapter: short-lived HS256 JWTs signed with
  SESSION_SECRET.
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

import jwt
import yaml
from pydantic import ValidationError

from domain.tenancy import MIN_SECRET_CHARS, SessionClaims, SessionError, TenantManifest


# ---- manifest_loader ---------------------------------------------------------------------------
class ManifestError(ValueError):
    """Raised when a manifest is unreadable or fails validation."""


def load_manifest(source: str | Path | dict[str, Any]) -> TenantManifest:
    """Parse a manifest from a YAML path, a YAML string, or an already-parsed dict."""
    if isinstance(source, dict):
        data: Any = source
        label = "<dict>"
    else:
        path = Path(source) if not isinstance(source, str) or "\n" not in source else None
        if path is not None and path.exists():
            label = str(path)
            text = path.read_text(encoding="utf-8")
        else:
            label = "<string>"
            text = str(source)
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ManifestError(f"{label}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ManifestError(f"{label}: manifest must be a mapping")
    try:
        return TenantManifest.model_validate(data)
    except ValidationError as exc:
        raise ManifestError(f"{label}: {exc}") from exc


def load_manifest_dir(directory: str | Path) -> dict[str, TenantManifest]:
    """Load every ``*.yaml``/``*.yml`` in a directory, keyed by tenant_id.

    Duplicate tenant ids or widget keys are rejected: either would break isolation.
    """
    root = Path(directory)
    if not root.is_dir():
        raise ManifestError(f"manifest directory not found: {root}")
    manifests: dict[str, TenantManifest] = {}
    keys: set[str] = set()
    for path in sorted([*root.glob("*.yaml"), *root.glob("*.yml")]):
        manifest = load_manifest(path)
        if manifest.tenant_id in manifests:
            raise ManifestError(f"{path}: duplicate tenant_id {manifest.tenant_id!r}")
        if manifest.widget_key in keys:
            raise ManifestError(f"{path}: duplicate widget_key")
        manifests[manifest.tenant_id] = manifest
        keys.add(manifest.widget_key)
    return manifests


class YamlManifestSource:
    """``ManifestSource`` over YAML files on disk."""

    def load(self, path: Path) -> TenantManifest:
        return load_manifest(path)


# ---- session_tokens ----------------------------------------------------------------------------
_AUDIENCE = "chat-api"
_ISSUER = "chatbot-platform"


class SessionIssuer:
    """JWT implementation of ``domain.tenancy.SessionTokenService``."""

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
