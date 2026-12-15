"""Deterministic builders shared by the tests: tenant manifests and a hash embedder."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

from domain.tenancy.manifest import TenantManifest

TEST_EMBED_DIM = 64


class HashEmbedder:
    """Deterministic bag-of-words embedder: similar texts get similar vectors."""

    model = "test-hash-embedder"

    def __init__(self, dim: int = TEST_EMBED_DIM) -> None:
        self.dim = dim
        self.calls: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        out = []
        for text in texts:
            vec = [0.0] * self.dim
            for word in re.findall(r"[a-zà-ÿ0-9]+", text.lower()):
                if len(word) < 3:
                    continue
                h = int(hashlib.md5(word.encode()).hexdigest(), 16)  # noqa: S324
                vec[h % self.dim] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out


def make_manifest(tenant_id: str = "acme-store", **overrides: Any) -> TenantManifest:
    data: dict[str, Any] = {
        "tenant_id": tenant_id,
        "version": 1,
        "widget_key": f"pk_test_{tenant_id}_0123456789",
        "allowed_origins": [f"https://www.{tenant_id}.example"],
        "persona": {"languages": ["en", "fr"], "refuse_topics": ["legal advice"]},
        "skills": {
            "site_search": {"enabled": True, "min_similarity": 0.3},
            "page_navigator": {
                "enabled": True,
                "links": {
                    "returns": f"https://www.{tenant_id}.example/help/returns",
                    "pricing": f"https://www.{tenant_id}.example/pricing",
                },
            },
            "handoff": {
                "enabled": True,
                "channels": {
                    "email": f"support@{tenant_id}.example",
                    "url": f"https://www.{tenant_id}.example/contact",
                },
            },
        },
    }
    data.update(overrides)
    return TenantManifest.model_validate(data)
