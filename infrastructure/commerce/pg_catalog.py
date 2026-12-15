"""Postgres product catalog: implements ProductCatalog (search) and ProductRepository.

Like every tenant table, ``catalog_items`` is isolated twice: RLS via ``Database.tenant_tx``
and an explicit ``tenant_id = $1`` predicate on every query.
"""

from __future__ import annotations

from collections.abc import Sequence

from domain.commerce.products import Product
from infrastructure.shared.database import Database

_SEARCH_SQL = """
SELECT sku, name, price, url, page_title
  FROM catalog_items
 WHERE tenant_id = $1
   AND (name ILIKE ANY($2::text[]) OR lower(sku) = ANY($3::text[]))
 ORDER BY name
 LIMIT $4
"""


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class PgProductCatalog:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def search(self, tenant_id: str, terms: Sequence[str], limit: int) -> list[Product]:
        words = [t for t in terms if t][:20]
        if not words:
            return []
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                _SEARCH_SQL, tenant_id, [_like(w) for w in words], [w.lower() for w in words], limit
            )
        return [
            Product(
                sku=r["sku"],
                name=r["name"],
                price=r["price"],
                url=r["url"],
                page_title=r["page_title"],
            )
            for r in rows
        ]

    async def replace_page_products(
        self, tenant_id: str, url: str, products: Sequence[Product]
    ) -> int:
        """Replace the products of the stored document ``url`` (none are kept if it is unknown).

        A product id listed on two pages belongs to the page indexed last.
        """
        async with self._db.tenant_tx(tenant_id) as conn:
            await conn.execute(
                "DELETE FROM catalog_items WHERE tenant_id = $1 AND url = $2", tenant_id, url
            )
            if not products:
                return 0
            doc_id = await conn.fetchval(
                "SELECT id FROM documents WHERE tenant_id = $1 AND url = $2", tenant_id, url
            )
            if doc_id is None:
                return 0
            await conn.executemany(
                """
                INSERT INTO catalog_items (tenant_id, sku, document_id, name, price, url,
                                           page_title)
                VALUES ($1, $2, $3, $4, $5, $6, $7)
                ON CONFLICT (tenant_id, sku) DO UPDATE
                   SET document_id = EXCLUDED.document_id, name = EXCLUDED.name,
                       price = EXCLUDED.price, url = EXCLUDED.url,
                       page_title = EXCLUDED.page_title, updated_at = now()
                """,
                [(tenant_id, p.sku, doc_id, p.name, p.price, url, p.page_title) for p in products],
            )
        return len(products)
