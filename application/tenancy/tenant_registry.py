"""Resolve the tenant server-side from the public widget key + the page origin.

The tenant is never taken from the request body.
"""

from __future__ import annotations

import hmac

from domain.tenancy.manifest import TenantManifest, normalize_origin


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
