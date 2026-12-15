"""Ports of the commerce context: where products come from and where they are kept."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from domain.commerce.products import Product


class ProductCatalog(Protocol):
    """Read side: the tenant's products, as found on its website."""

    async def search(self, tenant_id: str, terms: Sequence[str], limit: int) -> list[Product]:
        """Products whose name or id contains any of ``terms``."""
        ...


class ProductRepository(Protocol):
    """Write side, used by ingestion: a page's products replace what it listed before."""

    async def replace_page_products(
        self, tenant_id: str, url: str, products: Sequence[Product]
    ) -> int: ...


class ProductExtractor(Protocol):
    """Finds the products a page lists (its product markup)."""

    def __call__(self, html: str, url: str) -> list[Product]: ...
