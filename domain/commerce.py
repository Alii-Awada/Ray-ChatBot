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
    "panier dans svp cheapest cheap lowest least expensive total price combo moins cher "
    "possible minimum"
)
_STOP = frozenset(_STOP_WORDS.split())
# Words a visitor uses for a menu section that the section's own title may not contain:
# "an appetiser" finds "Small plates", "a drink" finds "Drinks".
_SYNONYMS: dict[str, frozenset[str]] = {
    word: frozenset(extra.split())
    for words, extra in (
        ("appetiser appetizer starter entree entrée side", "plate starter"),
        ("drink beverage boisson soda", "drink"),
        ("dessert sweet", "dessert"),
        ("food meal main dish plat", "pizza"),
        ("kid child children enfant", "kid"),
    )
    for word in words.split()
}
_CHEAP_RE = re.compile(
    r"\b(cheapest|cheap|lowest|least expensive|minimum|as little|moins cher|le moins)\b",
    re.IGNORECASE,
)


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
    category: str = ""  # the menu section that lists it ("Drinks"), if the page says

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


def _expanded(words: set[str]) -> set[str]:
    return words.union(*(_SYNONYMS.get(w, frozenset()) for w in words))


def search_terms(query: str) -> list[str]:
    """The words of a product query, singular and without filler words, plus the section
    words they stand for ("appetiser" -> "plate", "starter")."""
    return sorted(_expanded(_words(query)))


def label(product: Product) -> str:
    """``"Espresso (Drinks)"``: the name, with its menu section when known."""
    return f"{product.name} ({product.category})" if product.category else product.name


def wants_cheapest(query: str) -> bool:
    return bool(_CHEAP_RE.search(query))


def named_products(query: str, products: Iterable[Product]) -> list[Product]:
    """Products the query names in full: every word of the product's name is in the query.

    "How much is the Diavola?" names the Diavola; "pizza" alone names no product, and
    "sparkling" does not name "Sparkling Water". Longer (more specific) names come first.
    """
    words = _words(query)
    named = [p for p in products if (name := _words(p.name)) and name <= words]
    return sorted(named, key=lambda p: (-len(_words(p.name)), p.name))


# Eastern Arabic and Persian digits ("٢٠$") read as 0-9.
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_AMOUNT = (
    r"(?P<pre>[$€£]\s*)?(?P<amount>\d{1,5}(?:[.,]\d{1,2})?)"
    r"(?P<post>\s*(?:\$|€|£|dollars?|bucks|cad|usd|euros?|دولار))?"
)
# A ceiling stated outright ("under $10", "moins de 15", "أقل من 20") needs no currency sign;
# a budget ("for $20", "avec 20 $", "ب ٢٠$") does, so "pizza for 2" is not a price.
_CEILING_RE = re.compile(
    r"(?:under|below|less than|cheaper than|no more than|not more than|at most|up to|max(?:imum)?|"
    r"budget(?: of| is)?|within|moins de|en dessous de|sous|pas plus de|au plus|jusqu'?à|"
    r"maximum de|budget de|أقل من|اقل من|تحت|بحدود)\s*" + _AMOUNT,
    re.IGNORECASE,
)
_BUDGET_RE = re.compile(r"(?:\bfor|\bwith|\bpour|\bavec|\bب|بـ)\s*" + _AMOUNT, re.IGNORECASE)


def price_limit(query: str) -> Decimal | None:
    """The most the visitor wants to pay, if the query says: "products under $10" -> 10,
    "dinner for $20" -> 20, "بدي اتعشا ب ٢٠$" -> 20; "pizza for 2" -> ``None``."""
    text = query.translate(_DIGITS)
    for pattern, needs_currency in ((_CEILING_RE, False), (_BUDGET_RE, True)):
        for match in pattern.finditer(text):
            if needs_currency and not (match.group("pre") or match.group("post")):
                continue
            price = parse_price(match.group("amount"))
            if price is not None and price > 0:
                return price
    return None


def within_budget(products: Iterable[Product], limit: Decimal) -> list[Product]:
    """Products priced at most ``limit``, cheapest first."""
    return sorted((p for p in products if p.price <= limit), key=lambda p: (p.price, p.name))


def spread(products: Sequence[Product], count: int) -> list[Product]:
    """``count`` products picked evenly from a price-sorted list, its cheapest and dearest
    included: for a budget, a range of choices rather than only the cheapest drinks."""
    if count <= 0 or not products:
        return []
    if len(products) <= count:
        return list(products)
    if count == 1:
        return [products[-1]]
    step = (len(products) - 1) / (count - 1)
    return [products[int(i * step + 0.5)] for i in range(count)]


_PARTS_RE = re.compile(
    r",|;|\+|&|\band\b|\bet\b|\bplus\b|\bwith (?:a|an|another|some)\b", re.IGNORECASE
)


def suggest(query: str, products: Iterable[Product], limit: int) -> list[Product]:
    """What to offer for ``query``: for "pancakes and a latte", the best match per item;
    for a single item ("pancakes"), its best ``limit`` matches."""
    pool = list(products)
    cheapest = wants_cheapest(query)

    def ranked(text: str) -> list[Product]:
        found = rank_products(text, pool)
        return sorted(found, key=lambda p: p.price) if cheapest else found

    parts = [p for p in (x.strip() for x in _PARTS_RE.split(query)) if _words(p)]
    if len(parts) <= 1:
        return ranked(query)[:limit]
    picked: dict[str, Product] = {}
    for part in parts:
        best = next((p for p in ranked(part) if p.sku not in picked), None)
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
    section_terms = _expanded(terms)
    scored: list[tuple[float, str, Product]] = []
    for product in products:
        if q in {product.sku.lower(), product.name.lower()}:
            scored.append((float("inf"), product.name, product))
            continue
        name_words = _words(product.name) | _words(product.sku.replace("-", " "))
        shared = len(terms & name_words)
        # A section match ("a drink" -> Drinks) counts less than a name match.
        in_section = len(section_terms & _words(product.category)) > 0
        if shared or in_section:
            score = shared / max(len(terms), 1) + shared / (10 * max(len(name_words), 1))
            score += 0.25 if in_section else 0.0
            scored.append((score, product.name, product))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [p for _, _, p in scored]


# ---- catalog -----------------------------------------------------------------------------------
class ProductCatalog(Protocol):
    """Read side: the tenant's products, as found on its website."""

    async def search(self, tenant_id: str, terms: Sequence[str], limit: int) -> list[Product]:
        """Products whose name or id contains any of ``terms``."""
        ...

    async def priced_at_most(self, tenant_id: str, max_price: Decimal, limit: int) -> list[Product]:
        """Products priced at most ``max_price``, cheapest first."""
        ...


class ProductRepository(Protocol):
    """Write side, used by ingestion: a page's products replace what it listed before."""

    async def replace_page_products(
        self, tenant_id: str, url: str, products: Sequence[Product]
    ) -> int: ...


class ProductExtractor(Protocol):
    """Finds the products a page lists (its product markup)."""

    def __call__(self, html: str, url: str) -> list[Product]: ...
