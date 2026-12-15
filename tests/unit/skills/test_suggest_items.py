from __future__ import annotations

from application.skills.registry import SkillRegistry
from domain.skills.contract import SkillContext
from infrastructure.skills.suggest_items import NO_MATCHING_PRODUCT, SuggestItemsSkill
from tests.support.fakes import MENU_URL, FakeCatalog

CTX = SkillContext(
    tenant_id="acme-store",
    config={
        "enabled": True,
        "checkout_url": "https://www.acme-store.example/order",
        "max_items": 5,
    },
)


def test_suggest_items_is_read_only_and_loads() -> None:
    assert SuggestItemsSkill.side_effects is False
    SkillRegistry([SuggestItemsSkill(FakeCatalog())])  # the read-only registry accepts it


async def test_suggests_products_with_prices_and_citations() -> None:
    catalog = FakeCatalog()
    skill = SuggestItemsSkill(catalog)
    result = await skill.run(skill.input_schema(query="pancakes and a latte"), CTX)
    assert catalog.calls == [("acme-store", ["latte", "pancake"])]
    # One best match per requested item, in the order asked for.
    assert [(p.sku, p.price) for p in result.products] == [
        ("buttermilk-pancakes", "12.00"),
        ("latte", "4.75"),
    ]
    assert "Buttermilk Pancakes: $12.00 {{cite:0}}" in result.content
    # Facts only: no instructions a small model could echo into its answer.
    assert "Add to order" not in result.content and "checkout" not in result.content.lower()
    assert [c.url for c in result.citations] == [MENU_URL]


async def test_no_match_offers_nothing() -> None:
    skill = SuggestItemsSkill(FakeCatalog())
    result = await skill.run(skill.input_schema(query="sushi"), CTX)
    assert result.content.startswith(NO_MATCHING_PRODUCT)
    assert result.products == [] and result.citations == []


async def test_max_items_caps_the_offer() -> None:
    skill = SuggestItemsSkill(FakeCatalog())
    ctx = CTX.model_copy(update={"config": {**CTX.config, "max_items": 1}})
    result = await skill.run(skill.input_schema(query="classic pancakes latte"), ctx)
    assert len(result.products) == 1
