from __future__ import annotations

from decimal import Decimal

import pytest

from application.commerce.product_indexing import ProductIndexer
from domain.commerce.products import (
    Product,
    named_products,
    parse_price,
    rank_products,
    search_terms,
    suggest,
)
from infrastructure.commerce.product_markup import extract_products
from tests.support.fakes import MENU_URL, menu_products


@pytest.mark.parametrize(
    ("text", "expected"),
    [("13.50", "13.50"), ("$13.5", "13.50"), ("13,50 $", "13.50"), ("4", "4.00"), ("n/a", None)],
)
def test_parse_price(text: str, expected: str | None) -> None:
    assert parse_price(text) == (Decimal(expected) if expected else None)


def test_product_rejects_bad_data() -> None:
    with pytest.raises(ValueError, match="product id"):
        Product("bad id!", "X", Decimal(1), MENU_URL)
    with pytest.raises(ValueError, match="negative"):
        Product("x", "X", Decimal(-1), MENU_URL)


def test_search_terms_are_singular_without_filler() -> None:
    assert search_terms("I want some pancakes and two eggs please") == ["egg", "pancake", "two"]


def test_named_products_needs_every_word_of_the_name() -> None:
    pizzas = [
        Product("diavola", "Diavola", Decimal(21), MENU_URL),
        Product("sparkling-water", "Sparkling Water", Decimal(4), MENU_URL),
        Product("kids-pizza", "Kids Pizza", Decimal(10), MENU_URL),
    ]
    assert [p.sku for p in named_products("How much is the Diavola?", pizzas)] == ["diavola"]
    assert [p.sku for p in named_products("diavola and sparkling waters", pizzas)] == [
        "sparkling-water",
        "diavola",
    ]
    assert named_products("Is the sparkling one cold?", pizzas) == []
    assert named_products("Do you have pizza?", pizzas) == []
    assert named_products("What is the capital of France?", pizzas) == []


def test_rank_products_prefers_exact_then_specific() -> None:
    products = menu_products()
    assert [p.sku for p in rank_products("latte", products)] == ["latte"]
    assert rank_products("pancakes", products)[0].sku == "buttermilk-pancakes"
    assert rank_products("two eggs", products)[0].sku == "classic-two-egg"
    assert rank_products("pizza", products) == []


def test_suggest_gives_one_match_per_item_or_the_best_few_for_one_item() -> None:
    products = [
        *menu_products(),
        Product("kids-pancakes", "Kids Pancakes", Decimal("7.95"), MENU_URL),
    ]
    picked = suggest("buttermilk pancakes and a latte", products, 5)
    assert [p.sku for p in picked] == ["buttermilk-pancakes", "latte"]
    assert {p.sku for p in suggest("pancakes", products, 5)} == {
        "buttermilk-pancakes",
        "kids-pancakes",
    }
    assert [p.sku for p in suggest("latte, latte", products, 5)] == ["latte"]


MENU_HTML = """
<html><head><title>Menu | Fern &amp; Fire</title></head><body>
<button data-add data-id="classic-two-egg" data-name="Classic Two-Egg Breakfast"
        data-price="13.50">Add</button>
<button data-add data-id="classic-two-egg" data-name="Duplicate" data-price="1">Add</button>
<div data-sku="latte" data-name="  Latte " data-price="$4.75"></div>
<div data-id="no-price" data-name="Broken" data-price="ask us"></div>
<div data-name="No id" data-price="3.00"></div>
</body></html>
"""


def test_extract_products_from_markup() -> None:
    products = extract_products(MENU_HTML, MENU_URL)
    assert [(p.sku, p.name, p.price) for p in products] == [
        ("classic-two-egg", "Classic Two-Egg Breakfast", Decimal("13.50")),
        ("latte", "Latte", Decimal("4.75")),
    ]
    assert {p.url for p in products} == {MENU_URL}
    assert products[0].page_title == "Menu | Fern & Fire"


class _Repo:
    def __init__(self) -> None:
        self.pages: dict[tuple[str, str], list[Product]] = {}

    async def replace_page_products(self, tenant_id: str, url: str, products: list[Product]) -> int:
        self.pages[(tenant_id, url)] = list(products)
        return len(products)


async def test_indexer_replaces_each_page_products() -> None:
    repo = _Repo()
    indexer = ProductIndexer(extract_products, repo)
    await indexer.page_indexed("t1", MENU_URL, MENU_HTML)
    assert len(repo.pages[("t1", MENU_URL)]) == 2
    await indexer.page_indexed("t1", MENU_URL, "<html><body>No more menu</body></html>")
    assert repo.pages[("t1", MENU_URL)] == []  # a page that stops listing products clears them
