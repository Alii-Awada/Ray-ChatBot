"""Commerce: the products the tenant's website lists, with their prices.

Sections:

- products: Products as the tenant's website publishes them, and how a visitor's words find them.
- catalog: Ports of the commerce context: where products come from and where they are kept.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Protocol

# ---- products ----------------------------------------------------------------------------------
# The bot never changes a cart or places an order: it suggests products (name, price, page)
# and the widget offers an "Add to order" button for each. Only the visitor's click adds a
# product to the website's own cart, and the website's own checkout places the order.

_CENT = Decimal("0.01")
_PRICE_RE = re.compile(r"\d+(?:[.,]\d{1,2})?")
_SKU_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
_WORD_RE = re.compile(r"[a-z0-9]+")
# Filler and ordering words (EN/FR): "can you add a latte to my cart" searches for "latte".
_STOP_WORDS = (
    "a an the of and or with some please my me i id want would like to for can could you "
    "add put get have take order buy cart basket in into too also "
    "je j voudrais veux un une des le la les du de mon ma mes ajouter ajoute commander "
    "panier dans svp"
)
_STOP = frozenset(_STOP_WORDS.split())


def parse_price(text: str) -> Decimal | None:
    """``"13.50"``, ``"$13.50"``, ``"13,50 $"`` -> ``Decimal("13.50")``; ``None`` if unreadable."""
    match = _PRICE_RE.search(text)
    if match is None:
        return None
    try:
        price = Decimal(match.group(0).replace(",", "."))
    except InvalidOperation:
        return None
    return price.quantize(_CENT, rounding=ROUND_HALF_UP)


def valid_sku(sku: str) -> bool:
    return bool(_SKU_RE.match(sku))


@dataclass(frozen=True)
class Product:
    """A product found on the tenant's website; ``url`` is the page that lists it."""

    sku: str
    name: str
    price: Decimal
    url: str
    page_title: str = ""

    def __post_init__(self) -> None:
        if not valid_sku(self.sku):
            raise ValueError(f"invalid product id {self.sku!r}")
        if not self.name.strip():
            raise ValueError("product name is empty")
        if self.price < 0:
            raise ValueError("price must not be negative")


def money(amount: Decimal) -> str:
    return f"${amount.quantize(_CENT)}"


def _singular(word: str) -> str:
    if len(word) <= 3 or not word.endswith("s") or word.endswith(("ss", "us", "is")):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("oes", "ches", "shes", "xes")):
        return word[:-2]
    return word[:-1]


def _words(text: str) -> set[str]:
    return {_singular(w) for w in _WORD_RE.findall(text.lower()) if w not in _STOP}


def search_terms(query: str) -> list[str]:
    """The words of a product query, singular and without filler words."""
    return sorted(_words(query))


def named_products(query: str, products: Iterable[Product]) -> list[Product]:
    """Products the query names in full: every word of the product's name is in the query.

    "How much is the Diavola?" names the Diavola; "pizza" alone names no product, and
    "sparkling" does not name "Sparkling Water". Longer (more specific) names come first.
    """
    words = _words(query)
    named = [p for p in products if (name := _words(p.name)) and name <= words]
    return sorted(named, key=lambda p: (-len(_words(p.name)), p.name))


_PARTS_RE = re.compile(r",|;|\+|&|\band\b|\bet\b|\bplus\b|\bwith a\b", re.IGNORECASE)


def suggest(query: str, products: Iterable[Product], limit: int) -> list[Product]:
    """What to offer for ``query``: for "pancakes and a latte", the best match per item;
    for a single item ("pancakes"), its best ``limit`` matches."""
    pool = list(products)
    parts = [p for p in (x.strip() for x in _PARTS_RE.split(query)) if _words(p)]
    if len(parts) <= 1:
        return rank_products(query, pool)[:limit]
    picked: dict[str, Product] = {}
    for part in parts:
        best = next((p for p in rank_products(part, pool) if p.sku not in picked), None)
        if best is not None:
            picked[best.sku] = best
    return list(picked.values())[:limit]


def rank_products(query: str, products: Iterable[Product]) -> list[Product]:
    """Products matching ``query``, best first: exact id or name, then by shared words.

    A product matches only when it shares at least one word with the query; among equal
    matches the more specific name (fewer other words) wins.
    """
    q = query.strip().lower()
    terms = _words(query)
    scored: list[tuple[float, str, Product]] = []
    for product in products:
        if q in {product.sku.lower(), product.name.lower()}:
            scored.append((float("inf"), product.name, product))
            continue
        name_words = _words(product.name) | _words(product.sku.replace("-", " "))
        shared = len(terms & name_words)
        if shared:
            score = shared / max(len(terms), 1) + shared / (10 * max(len(name_words), 1))
            scored.append((score, product.name, product))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [p for _, _, p in scored]


# ---- catalog -----------------------------------------------------------------------------------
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
