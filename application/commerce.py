"""Keeps the product catalog in step with the site: every indexed page's products replace
what that page listed before (a page that no longer lists products clears its own).

Commerce use cases: indexing the products found on the site's pages.
"""

from __future__ import annotations

import logging

from domain.commerce import ProductExtractor, ProductRepository

# ---- product_indexing --------------------------------------------------------------------------
logger = logging.getLogger("commerce.indexing")


class ProductIndexer:
    """A ``PageObserver`` for the ingestion pipeline."""

    def __init__(self, extractor: ProductExtractor, products: ProductRepository) -> None:
        self._extract = extractor
        self._products = products

    async def page_indexed(self, tenant_id: str, url: str, html: str) -> None:
        products = self._extract(html, url)
        stored = await self._products.replace_page_products(tenant_id, url, products)
        if products:
            logger.info("products_indexed", extra={"url": url, "products": stored})
