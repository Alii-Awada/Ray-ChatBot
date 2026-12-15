"""site_search: hybrid search over the tenant's indexed public content.

The "I don't know" threshold rests on vector similarity. A question that is only a product
name ("How much is the Diavola?") embeds poorly against a menu chunk listing several items,
so when the threshold is missed and the question names a product of the tenant's catalog
(built from the site's own product markup), the skill answers from that product and from
the page text that mentions it by name. Anything else below the threshold stays "not found".
"""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, Field

from domain.commerce.catalog import ProductCatalog
from domain.commerce.products import Product, money, named_products, search_terms
from domain.knowledge.retrieval import Retriever
from domain.skills.contract import Citation, SkillContext, SkillResult, cite

NO_RESULTS = (
    "NO_RELEVANT_CONTENT: the knowledge base has nothing reliable for this query. "
    "Do not guess. Tell the user you don't know and offer human support (handoff tool)."
)
_MAX_NAMED = 5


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
        products: list[Product] = []
        if not hits or max(h.similarity for h in hits) < min_similarity:
            products = await self._named_products(ctx.tenant_id, args.query)
            if not products:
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
                f"- {p.name}: {money(p.price)} {cite(source(p.url, p.page_title or p.url))}"
                for p in products
            ]
            blocks.append(
                "Products named in the question (from the site's listings):\n" + "\n".join(lines)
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

    async def _named_products(self, tenant_id: str, query: str) -> list[Product]:
        terms = search_terms(query)
        if self._catalog is None or not terms:
            return []
        candidates = await self._catalog.search(tenant_id, terms, 50)
        return named_products(query, candidates)[:_MAX_NAMED]
