"""Commerce adapters: product markup extraction and the Postgres product catalog.

Sections:

- pg_catalog: Postgres product catalog: implements ProductCatalog (search) and ProductRepository.
- product_markup: Reads products from a page's markup.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from decimal import Decimal

from bs4 import BeautifulSoup, Tag

from domain.commerce import Product, parse_price, valid_sku
from infrastructure.shared import Database

# ---- pg_catalog --------------------------------------------------------------------------------
# Like every tenant table, ``catalog_items`` is isolated twice: RLS via ``Database.tenant_tx``
# and an explicit ``tenant_id = $1`` predicate on every query.

_SEARCH_SQL = """
SELECT sku, name, price, url, page_title, category
  FROM catalog_items
 WHERE tenant_id = $1
   AND (name ILIKE ANY($2::text[]) OR category ILIKE ANY($2::text[])
        OR lower(sku) = ANY($3::text[]))
 ORDER BY name
 LIMIT $4
"""


_PRICED_AT_MOST_SQL = """
SELECT sku, name, price, url, page_title, category
  FROM catalog_items
 WHERE tenant_id = $1 AND price <= $2
 ORDER BY price, name
 LIMIT $3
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
                category=r["category"],
            )
            for r in rows
        ]

    async def priced_at_most(self, tenant_id: str, max_price: Decimal, limit: int) -> list[Product]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(_PRICED_AT_MOST_SQL, tenant_id, max_price, limit)
        return [
            Product(
                sku=r["sku"],
                name=r["name"],
                price=r["price"],
                url=r["url"],
                page_title=r["page_title"],
                category=r["category"],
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
                                           page_title, category)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                ON CONFLICT (tenant_id, sku) DO UPDATE
                   SET document_id = EXCLUDED.document_id, name = EXCLUDED.name,
                       price = EXCLUDED.price, url = EXCLUDED.url,
                       page_title = EXCLUDED.page_title, category = EXCLUDED.category,
                       updated_at = now()
                """,
                [
                    (tenant_id, p.sku, doc_id, p.name, p.price, url, p.page_title, p.category)
                    for p in products
                ],
            )
        return len(products)


# ---- product_markup ----------------------------------------------------------------------------
# Convention: any element carrying ``data-name`` and ``data-price`` plus an id in
# ``data-sku``, ``data-product-id`` or ``data-id`` is a product, e.g. the menu's
# ``<button data-add data-id="classic-two-egg" data-name="Classic Two-Egg Breakfast"
# data-price="13.50">``. Prices come from the site, so the bot quotes what the site charges.

logger = logging.getLogger("commerce.markup")

_ID_ATTRS = ("data-sku", "data-product-id", "data-id")
MAX_PRODUCTS_PER_PAGE = 500


def _attr(tag: Tag, name: str) -> str:
    value = tag.get(name)
    if isinstance(value, list):
        value = " ".join(value)
    return (value or "").strip()


def _category(tag: Tag) -> str:
    """The product's section: its ``data-category``, else the nearest heading above it
    ("Drinks"), without a parenthesised note ("Kids (12 and under)" -> "Kids")."""
    text = _attr(tag, "data-category")
    if not text:
        heading = tag.find_previous("h2")
        text = heading.get_text(" ", strip=True) if isinstance(heading, Tag) else ""
    return " ".join(re.sub(r"\s*\([^)]*\)", "", text).split())[:80]


def extract_products(html: str, url: str) -> list[Product]:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    found: dict[str, Product] = {}
    for tag in soup.find_all(True, attrs={"data-name": True, "data-price": True}):
        if not isinstance(tag, Tag):
            continue
        sku = next((v for a in _ID_ATTRS if (v := _attr(tag, a))), "")
        name = " ".join(_attr(tag, "data-name").split())[:200]
        price = parse_price(_attr(tag, "data-price"))
        if not valid_sku(sku) or not name or price is None:
            logger.debug("product_markup_skipped", extra={"url": url, "sku": sku[:64]})
            continue
        product = Product(
            sku=sku, name=name, price=price, url=url, page_title=title, category=_category(tag)
        )
        found.setdefault(sku, product)
        if len(found) >= MAX_PRODUCTS_PER_PAGE:
            break
    return list(found.values())
