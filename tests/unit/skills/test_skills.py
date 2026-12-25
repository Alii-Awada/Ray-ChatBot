from __future__ import annotations

import uuid
from decimal import Decimal

from domain.commerce import Product
from domain.knowledge import RetrievedChunk
from domain.skills import SkillContext
from infrastructure.skills import (
    NO_RESULTS,
    HandoffArgs,
    HandoffSkill,
    PageNavigatorArgs,
    PageNavigatorSkill,
    SiteSearchArgs,
    SiteSearchSkill,
)
from tests.support.fakes import FakeCatalog, FakeRetriever


def hit(url: str, sim: float, content: str = "text", section: str = "") -> RetrievedChunk:
    return RetrievedChunk(uuid.uuid4(), url, "Title", section, content, sim, sim)


def ctx(config: dict[str, object]) -> SkillContext:
    return SkillContext(tenant_id="t1", config=config)


async def test_site_search_dedupes_sources_and_uses_placeholders() -> None:
    r = FakeRetriever(
        [
            hit("https://a/1", 0.8, "one"),
            hit("https://a/1", 0.7, "two", "S"),
            hit("https://a/2", 0.6, "three"),
        ]
    )
    res = await SiteSearchSkill(r).run(SiteSearchArgs(query="returns"), ctx({"top_k": 3}))
    assert [c.url for c in res.citations] == ["https://a/1", "https://a/2"]
    assert res.content.count("{{cite:0}}") == 2 and "{{cite:1}}" in res.content
    assert r.calls == [("t1", "returns", 3)]


async def test_site_search_below_threshold_says_no_results() -> None:
    r = FakeRetriever([hit("https://a/1", 0.2)])
    res = await SiteSearchSkill(r).run(SiteSearchArgs(query="x y"), ctx({"min_similarity": 0.45}))
    assert res.content == NO_RESULTS and res.citations == []
    empty = await SiteSearchSkill(FakeRetriever([])).run(SiteSearchArgs(query="x y"), ctx({}))
    assert empty.content == NO_RESULTS


MENU = "https://pizza.example/menu"
DIAVOLA = Product("diavola", "Diavola", Decimal("21.00"), MENU, "Menu")


async def test_site_search_below_threshold_answers_a_product_the_question_names() -> None:
    r = FakeRetriever(
        [
            hit(MENU, 0.40, "Diavola $21.00 Spicy salami, chili oil", "Menu > Pizzas"),
            hit(MENU, 0.38, "Margherita $17.00 Tomato, basil", "Menu > Pizzas"),
            hit("https://pizza.example/faq", 0.0, "We open at 11:30"),
        ]
    )
    skill = SiteSearchSkill(r, FakeCatalog([DIAVOLA]))
    res = await skill.run(SiteSearchArgs(query="How much is the Diavola?"), ctx({}))
    assert [c.url for c in res.citations] == [MENU]
    assert "Diavola: $21.00 {{cite:0}}" in res.content
    assert "chili oil" in res.content and "Margherita" not in res.content
    assert "We open" not in res.content


async def test_site_search_below_threshold_without_a_named_product_says_no_results() -> None:
    r = FakeRetriever([hit(MENU, 0.42, "Diavola $21.00")])
    skill = SiteSearchSkill(r, FakeCatalog([DIAVOLA]))
    for query in ("What is the capital of France?", "spicy food"):
        res = await skill.run(SiteSearchArgs(query=query), ctx({}))
        assert res.content == NO_RESULTS and res.citations == []
    no_catalog = await SiteSearchSkill(r).run(SiteSearchArgs(query="Diavola"), ctx({}))
    assert no_catalog.content == NO_RESULTS


async def test_page_navigator_matches_and_falls_back_to_full_list() -> None:
    links = {
        "returns": "https://a/returns",
        "pricing": "https://a/pricing",
        "contact_us": "https://a/c",
    }
    nav = PageNavigatorSkill()
    res = await nav.run(PageNavigatorArgs(topic="Returns policy"), ctx({"links": links}))
    assert [c.url for c in res.citations] == ["https://a/returns"]
    res = await nav.run(PageNavigatorArgs(topic="contact"), ctx({"links": links}))
    assert res.citations[0].url == "https://a/c"
    res = await nav.run(PageNavigatorArgs(topic="zzz"), ctx({"links": links}))
    assert len(res.citations) == 3 and "No exact match" in res.content
    res = await nav.run(PageNavigatorArgs(topic="x"), ctx({}))
    assert res.citations == []


async def test_handoff_lists_configured_channels() -> None:
    res = await HandoffSkill().run(
        HandoffArgs(), ctx({"channels": {"email": "s@a.com", "url": "https://a/contact"}})
    )
    assert "s@a.com" in res.content and res.citations[0].url == "https://a/contact"
    none = await HandoffSkill().run(HandoffArgs(), ctx({"channels": {}}))
    assert "No human support" in none.content


async def test_site_search_answers_a_price_ceiling_from_the_catalog() -> None:
    sorbet = Product("lemon-sorbet", "Lemon Sorbet", Decimal("6.50"), MENU, "Menu")
    lemonade = Product("house-lemonade", "House Lemonade", Decimal("5.00"), MENU, "Menu")
    r = FakeRetriever([hit(MENU, 0.30, "Diavola $21.00")])  # nothing passes the threshold
    skill = SiteSearchSkill(r, FakeCatalog([DIAVOLA, sorbet, lemonade]))
    res = await skill.run(SiteSearchArgs(query="what products under 10$ we have?"), ctx({}))
    assert "priced at most $10.00" in res.content
    assert res.content.index("House Lemonade: $5.00") < res.content.index("Lemon Sorbet: $6.50")
    assert "Diavola" not in res.content and [c.url for c in res.citations] == [MENU]

    none = await skill.run(SiteSearchArgs(query="anything under $2?"), ctx({}))
    assert "none: nothing costs $2.00 or less" in none.content
