"""suggest_items: find products on the site with their prices, for the visitor to order.

Read-only: the result is a list of products (from the catalog built while crawling) that
the widget shows on an "Add to order" card. The skill changes nothing; the visitor's click
adds a product to the website's own cart, and the website's checkout places the order.
"""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, Field

from domain.commerce.catalog import ProductCatalog
from domain.commerce.products import money, search_terms, suggest
from domain.skills.contract import Citation, ProductOffer, SkillContext, SkillResult, cite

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
        if not ranked:
            return SkillResult(
                content=f"{NO_MATCHING_PRODUCT}: no product on this site matches "
                f"'{args.query}'. Tell the user, and suggest the menu or other products."
            )
        pages = list(dict.fromkeys(p.url for p in ranked))
        titles = {p.url: p.page_title or "Menu" for p in ranked}
        citations = [Citation(title=titles[url], url=url) for url in pages]
        lines = [f"- {p.name}: {money(p.price)} {cite(pages.index(p.url))}" for p in ranked]
        return SkillResult(
            content="\n".join(["Products (prices before taxes and delivery):", *lines]),
            citations=citations,
            products=[
                ProductOffer(sku=p.sku, name=p.name, price=str(p.price), url=p.url) for p in ranked
            ],
        )
