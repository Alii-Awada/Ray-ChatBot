"""Built-in skills: site_search, page_navigator, handoff.

Sections:

- handoff: return the tenant's human support channels.
- page_navigator: map an intent to curated deep links from the manifest.
- site_search: hybrid search over the tenant's indexed public content.
- suggest_items: find products on the site with their prices, for the visitor to order.
- view_order: the visitor's cart and recent orders, as a JSON object.
"""

from __future__ import annotations

import json
import re
import unicodedata
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any, ClassVar
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field

from domain.commerce import (
    Product,
    ProductCatalog,
    label,
    money,
    named_products,
    price_limit,
    search_terms,
    spread,
    suggest,
    within_budget,
)
from domain.knowledge import Retriever
from domain.skills import (
    CartLine,
    Citation,
    OrderSnapshot,
    PlacedOrder,
    ProductOffer,
    SkillContext,
    SkillResult,
    cite,
)


# ---- handoff -----------------------------------------------------------------------------------
class HandoffArgs(BaseModel):
    reason: str = Field(
        default="",
        max_length=200,
        description="Short reason, e.g. 'user asked for a human' or 'no answer found'.",
    )


class HandoffSkill:
    name: ClassVar[str] = "handoff"
    description: ClassVar[str] = (
        "Get the ways to reach human support (email, contact page, ticket form). Use it when "
        "the user asks for a person, when you cannot find the answer, or for account-specific "
        "problems you cannot see."
    )
    input_schema: ClassVar[type[BaseModel]] = HandoffArgs
    requires_auth: ClassVar[bool] = False
    required_scopes: ClassVar[list[str]] = []
    side_effects: ClassVar[bool] = False

    async def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        channels = ctx.config.get("channels") or {}
        lines: list[str] = []
        citations: list[Citation] = []
        if channels.get("url"):
            citations.append(Citation(title="Contact support", url=str(channels["url"])))
            lines.append(f"- Contact page: {channels['url']} {cite(len(citations) - 1)}")
        if channels.get("ticket_url"):
            citations.append(
                Citation(title="Open a support ticket", url=str(channels["ticket_url"]))
            )
            lines.append(
                f"- Support ticket form: {channels['ticket_url']} {cite(len(citations) - 1)}"
            )
        if channels.get("email"):
            lines.append(f"- Email: {channels['email']}")
        if not lines:
            return SkillResult(content="No human support channel is configured for this site.")
        return SkillResult(
            content="Human support options:\n" + "\n".join(lines), citations=citations
        )


# ---- page_navigator ----------------------------------------------------------------------------
def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).strip()


def _score(topic: str, key: str) -> float:
    t, k = _norm(topic), _norm(key.replace("_", " "))
    t_words, k_words = set(t.split()), set(k.split())
    overlap = len(t_words & k_words) / max(1, len(k_words))
    return max(overlap, SequenceMatcher(None, t, k).ratio())


class PageNavigatorArgs(BaseModel):
    topic: str = Field(
        min_length=1,
        max_length=120,
        description="What page the user wants, in a few words, e.g. 'returns policy', 'pricing'.",
    )


class PageNavigatorSkill:
    name: ClassVar[str] = "page_navigator"
    description: ClassVar[str] = (
        "Find the official page for a topic (e.g. pricing, returns, contact, account settings) "
        "so you can give the user a direct link. Use it when the user asks where something is "
        "or would benefit from a link."
    )
    input_schema: ClassVar[type[BaseModel]] = PageNavigatorArgs
    requires_auth: ClassVar[bool] = False
    required_scopes: ClassVar[list[str]] = []
    side_effects: ClassVar[bool] = False

    def __init__(self, *, match_threshold: float = 0.6, max_links: int = 3) -> None:
        self._threshold = match_threshold
        self._max_links = max_links

    async def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        assert isinstance(args, PageNavigatorArgs)
        links: dict[str, str] = {k: str(v) for k, v in (ctx.config.get("links") or {}).items()}
        if not links:
            return SkillResult(content="No curated links are configured for this site.")
        ranked = sorted(links.items(), key=lambda kv: _score(args.topic, kv[0]), reverse=True)
        matches = [kv for kv in ranked if _score(args.topic, kv[0]) >= self._threshold]
        if matches:
            chosen = matches[: self._max_links]
            header = "Matching pages:"
        else:
            chosen = ranked
            header = "No exact match. All curated pages (pick one only if it truly fits):"
        citations = [Citation(title=key.replace("_", " ").title(), url=url) for key, url in chosen]
        lines = [
            f"- {key.replace('_', ' ')}: {url} {cite(i)}" for i, (key, url) in enumerate(chosen)
        ]
        return SkillResult(content="\n".join([header, *lines]), citations=citations)


# ---- site_search -------------------------------------------------------------------------------
# The "I don't know" threshold rests on vector similarity. A question that is only a product
# name ("How much is the Diavola?") embeds poorly against a menu chunk listing several items,
# so when the threshold is missed and the question names a product of the tenant's catalog
# (built from the site's own product markup), the skill answers from that product and from
# the page text that mentions it by name. Anything else below the threshold stays "not found".

NO_RESULTS = (
    "NO_RELEVANT_CONTENT: the knowledge base has nothing reliable for this query. "
    "Do not guess. Tell the user you don't know and offer human support (handoff tool)."
)
_MAX_NAMED = 5
_MAX_BUDGET = 25


class SiteSearchArgs(BaseModel):
    query: str = Field(
        min_length=2,
        max_length=300,
        description=(
            "A standalone search query, rewritten from the conversation so it makes sense "
            "on its own (resolve pronouns like 'it' or 'that plan'). Same language as the user."
        ),
    )


class SiteSearchSkill:
    name: ClassVar[str] = "site_search"
    description: ClassVar[str] = (
        "Search the website's public content (help pages, policies, product and pricing "
        "pages). Use it for any factual question about the company, its products or policies "
        "before answering. Returns numbered sources to cite."
    )
    input_schema: ClassVar[type[BaseModel]] = SiteSearchArgs
    requires_auth: ClassVar[bool] = False
    required_scopes: ClassVar[list[str]] = []
    side_effects: ClassVar[bool] = False

    def __init__(
        self,
        retriever: Retriever,
        catalog: ProductCatalog | None = None,
        *,
        max_chars_per_chunk: int = 2400,
    ) -> None:
        self._retriever = retriever
        self._catalog = catalog
        self._max_chars = max_chars_per_chunk

    async def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        assert isinstance(args, SiteSearchArgs)
        top_k = int(ctx.config.get("top_k", 5))
        min_similarity = float(ctx.config.get("min_similarity", 0.45))
        hits = await self._retriever.search(ctx.tenant_id, args.query, top_k=top_k)

        # "I don't know" threshold: the best vector match must clear min_similarity.
        # Keyword-only hits (similarity 0) never qualify on their own; below the threshold
        # only a product the question names, and the passages that mention it, count.
        # "What do you have under $15?": the catalog answers a price ceiling directly,
        # because no passage of the site is about "products under $15".
        limit = price_limit(args.query)
        budget = await self._within_budget(ctx.tenant_id, limit)
        products: list[Product] = []
        if not hits or max(h.similarity for h in hits) < min_similarity:
            products = await self._named_products(ctx.tenant_id, args.query)
            if not products and limit is None:
                return SkillResult(content=NO_RESULTS)
            names = [p.name.lower() for p in products]
            hits = [h for h in hits if any(n in h.content.lower() for n in names)]

        citations: list[Citation] = []
        url_index: dict[str, int] = {}
        blocks: list[str] = []

        def source(url: str, title: str) -> int:
            if url not in url_index:
                url_index[url] = len(citations)
                citations.append(Citation(title=title[:200], url=url))
            return url_index[url]

        if products:
            lines = [
                f"- {label(p)}: {money(p.price)} {cite(source(p.url, p.page_title or p.url))}"
                for p in products
            ]
            blocks.append(
                "Products named in the question (from the site's listings):\n" + "\n".join(lines)
            )
        if limit is not None:
            lines = [
                f"- {label(p)}: {money(p.price)} {cite(source(p.url, p.page_title or p.url))}"
                for p in budget
            ]
            blocks.append(
                f"Products priced at most {money(limit)} before taxes, cheapest first (the "
                "site's full list; name only these, with these prices):\n"
                + ("\n".join(lines) if lines else f"none: nothing costs {money(limit)} or less.")
            )
        for hit in hits:
            title = hit.title or hit.url
            if hit.section_path and hit.section_path not in title:
                title = f"{title} — {hit.section_path}"
            index = source(hit.url, title)
            text = hit.content[: self._max_chars]
            heading = f"{hit.title} > {hit.section_path}" if hit.section_path else hit.title
            blocks.append(f"Source {cite(index)} ({heading}):\n{text}")
        return SkillResult(content="\n\n---\n\n".join(blocks), citations=citations)

    async def _within_budget(self, tenant_id: str, limit: Decimal | None) -> list[Product]:
        if self._catalog is None or limit is None:
            return []
        return await self._catalog.priced_at_most(tenant_id, limit, _MAX_BUDGET)

    async def _named_products(self, tenant_id: str, query: str) -> list[Product]:
        terms = search_terms(query)
        if self._catalog is None or not terms:
            return []
        candidates = await self._catalog.search(tenant_id, terms, 50)
        return named_products(query, candidates)[:_MAX_NAMED]


# ---- suggest_items -----------------------------------------------------------------------------
# Read-only: the result is a list of products (from the catalog built while crawling) that
# the widget shows on an "Add to order" card. The skill changes nothing; the visitor's click
# adds a product to the website's own cart, and the website's checkout places the order.

NO_MATCHING_PRODUCT = "NO_MATCHING_PRODUCT"


class SuggestItemsArgs(BaseModel):
    query: str = Field(
        min_length=1,
        max_length=200,
        description="The products the user wants, in their words, e.g. 'pancakes and a latte'.",
    )


class SuggestItemsSkill:
    name: ClassVar[str] = "suggest_items"
    description: ClassVar[str] = (
        "Find products the user can order, with their exact names and prices. Use it when the "
        "user wants to order, buy or add something, or asks what to get. The user sees the "
        "products with an 'Add to order' button and a Checkout button; you cannot add them "
        "yourself."
    )
    input_schema: ClassVar[type[BaseModel]] = SuggestItemsArgs
    requires_auth: ClassVar[bool] = False
    required_scopes: ClassVar[list[str]] = []
    side_effects: ClassVar[bool] = False

    def __init__(self, catalog: ProductCatalog, *, search_limit: int = 50) -> None:
        self._catalog = catalog
        self._search_limit = search_limit

    async def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        assert isinstance(args, SuggestItemsArgs)
        max_items = int(ctx.config.get("max_items") or 5)
        terms = search_terms(args.query)
        found = await self._catalog.search(ctx.tenant_id, terms, self._search_limit)
        ranked = suggest(args.query, found, max_items)
        limit = price_limit(args.query)
        listed = ranked  # what the model reads; ``ranked`` is what the card offers
        if limit is not None:
            # "a dessert under $8": the words pick the products, the ceiling filters them.
            # "what can I get for $20": no product named, so the model reads everything that
            # fits and the card offers a spread across that price range.
            if ranked:
                ranked = listed = within_budget(ranked, limit)
            else:
                listed = await self._catalog.priced_at_most(ctx.tenant_id, limit, _MAX_BUDGET)
                ranked = spread(listed, max_items)
        if not ranked:
            return SkillResult(
                content=f"{NO_MATCHING_PRODUCT}: no product on this site matches "
                f"'{args.query}'. Tell the user, and suggest the menu or other products."
            )
        pages = list(dict.fromkeys(p.url for p in listed))
        titles = {p.url: p.page_title or "Menu" for p in listed}
        citations = [Citation(title=titles[url], url=url) for url in pages]
        lines = [f"- {label(p)}: {money(p.price)} {cite(pages.index(p.url))}" for p in listed]
        heading = "Products (prices before taxes and delivery):"
        if limit is not None and listed is not ranked:
            heading = (
                f"Everything priced at most {money(limit)} before taxes, cheapest first. "
                "Name only these products, with these prices; to combine several, add up "
                "the total and keep it within the budget:"
            )
        return SkillResult(
            content="\n".join([heading, *lines]),
            citations=citations,
            products=[
                ProductOffer(sku=p.sku, name=p.name, price=str(p.price), url=p.url) for p in ranked
            ],
        )


# ---- view_order --------------------------------------------------------------------------------
# Read-only. The website keeps its cart and orders in the visitor's browser; when the site
# shares them, the widget sends a snapshot with every message, so each call sees the cart as
# it is right now, including changes the visitor just made. The skill only reads that
# snapshot (``SkillContext.order``): it cannot see or change anything on the server, and the
# data is the visitor's own, not verified by the business.

NO_ORDER_DATA = "NO_ORDER_DATA"


class ViewOrderArgs(BaseModel):
    model_config = ConfigDict(extra="ignore")  # small models add stray keys

    order_number: str | None = Field(
        default=None,
        max_length=32,
        description="An order number the user mentioned, e.g. 'FF-12345'. Omit for the cart "
        "and all recent orders.",
    )


def _money(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01'))}"


def _line(line: CartLine) -> dict[str, Any]:
    return {
        "id": line.id,
        "name": line.name,
        "qty": line.qty,
        "unit_price": _money(line.price),
        "line_total": _money(line.price * line.qty),
    }


def _order(order: PlacedOrder) -> dict[str, Any]:
    out: dict[str, Any] = {"number": order.number}
    for key in ("placed_at", "mode", "when", "status", "cancellable"):
        value = getattr(order, key)
        if value is not None:
            out[key] = value
    out["items"] = [_line(i) for i in order.items]
    if order.total is not None:
        out["total"] = _money(order.total)
    return out


def order_json(snapshot: OrderSnapshot, order_number: str | None = None) -> dict[str, Any]:
    """The JSON object the model reads (also handy for tests and debugging)."""
    subtotal = sum((line.price * line.qty for line in snapshot.cart), Decimal(0))
    orders = snapshot.orders
    payload: dict[str, Any] = {
        "source": "the visitor's browser, shared by the website for this message; "
        "the visitor can change it at any time",
        "cart": {
            "items": [_line(line) for line in snapshot.cart],
            "item_count": sum(line.qty for line in snapshot.cart),
            "subtotal_before_taxes": _money(subtotal),
        },
    }
    if order_number:
        wanted = order_number.strip().upper()
        orders = [o for o in orders if o.number.upper() == wanted]
        if not orders:
            payload["order_not_found"] = order_number.strip()
    payload["orders"] = [_order(o) for o in orders]
    return payload


class ViewOrderSkill:
    name: ClassVar[str] = "view_order"
    description: ClassVar[str] = (
        "Read the user's current cart and recent orders on this website (items, quantities, "
        "prices, totals, order status) as JSON. Use it when the user asks what is in their "
        "cart or order, about a change they made, or about an order's status. Read-only: you "
        "cannot change the cart or an order."
    )
    input_schema: ClassVar[type[BaseModel]] = ViewOrderArgs
    requires_auth: ClassVar[bool] = False
    required_scopes: ClassVar[list[str]] = []
    side_effects: ClassVar[bool] = False

    async def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        assert isinstance(args, ViewOrderArgs)
        cart_url = str(ctx.config.get("cart_url") or "")
        track_url = str(ctx.config.get("track_url") or "")
        citations = [Citation(title="Your order", url=cart_url)] if cart_url else []
        ref = f" {cite(0)}" if citations else ""
        snapshot = ctx.order
        if snapshot is None:
            return SkillResult(
                content=f"{NO_ORDER_DATA}: the website did not share a cart or orders for "
                f"this message{ref}. Say you can't see their cart from here and point them "
                "to the order page.",
                citations=citations,
                sensitive=True,
            )
        payload = order_json(snapshot, args.order_number)
        if track_url:
            for order in payload["orders"]:
                citations.append(
                    Citation(
                        title=f"Order {order['number']}",
                        url=f"{track_url}?n={quote(order['number'], safe='')}",
                    )
                )
                order["tracking_page"] = cite(len(citations) - 1)
        body = json.dumps(payload, ensure_ascii=False, indent=1)
        return SkillResult(
            content=f"The user's cart and orders{ref} (JSON):\n{body}",
            citations=citations,
            sensitive=True,
        )
