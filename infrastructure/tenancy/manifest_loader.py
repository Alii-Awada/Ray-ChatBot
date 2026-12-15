"""Load and validate manifests from YAML."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from domain.tenancy.manifest import TenantManifest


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
