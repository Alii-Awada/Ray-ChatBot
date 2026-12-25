from __future__ import annotations

from decimal import Decimal

import pytest

from application.commerce import ProductIndexer
from domain.commerce import (
    Product,
    label,
    named_products,
    parse_price,
    price_limit,
    rank_products,
    search_terms,
    spread,
    suggest,
    within_budget,
)
from infrastructure.commerce import extract_products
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


@pytest.mark.parametrize(
    ("query", "limit"),
    [
        ("what products under 10$ we have?", "10"),
        ("what products under $15 we have?", "15"),
        ("anything less than 12.50?", "12.50"),
        ("a gift under 50$ for a vegan", "50"),
        ("dinner for $20", "20"),
        ("je veux manger avec 20 $", "20"),
        ("quelque chose à moins de 8", "8"),
        ("بدي اتعشا ب ٢٠$ شو في عندكم", "20"),
        ("شي أقل من 15", "15"),
    ],
)
def test_price_limit_reads_a_ceiling_or_a_budget(query: str, limit: str) -> None:
    assert price_limit(query) == Decimal(limit)


@pytest.mark.parametrize(
    "query", ["a pizza for 2", "table for 4 at 19:00", "how much is the Diavola?", "kinder?"]
)
def test_price_limit_ignores_numbers_that_are_not_prices(query: str) -> None:
    assert price_limit(query) is None


def test_within_budget_keeps_what_fits_cheapest_first() -> None:
    picked = within_budget(menu_products(), Decimal("12.00"))
    assert [p.sku for p in picked] == ["latte", "buttermilk-pancakes"]


def test_spread_covers_the_price_range() -> None:
    items = [Product(f"p{i}", f"P{i}", Decimal(i), MENU_URL) for i in range(1, 11)]
    assert [p.sku for p in spread(items, 3)] == ["p1", "p6", "p10"]
    assert spread(items[:2], 5) == items[:2] and spread(items, 0) == []


def test_products_take_their_section_from_the_heading_above() -> None:
    html = """<main><h2>Drinks</h2><button data-id="espresso" data-name="Espresso"
      data-price="3.50">Add</button><h2>Kids (12 and under)</h2><button data-id="kids"
      data-name="Kids' Cheese Pizza" data-price="10.00" data-category="">Add</button></main>"""
    found = {p.sku: p.category for p in extract_products(html, MENU_URL)}
    assert found == {"espresso": "Drinks", "kids": "Kids"}


SMALL = "Small plates & salads"
MENU = [
    Product("espresso", "Espresso", Decimal("3.50"), MENU_URL, category="Drinks"),
    Product("lemonade", "House Lemonade", Decimal("5.00"), MENU_URL, category="Drinks"),
    Product(
        "knots", "Garlic Knots (6)", Decimal("8.00"), MENU_URL, category="Small plates & salads"
    ),
    Product(
        "arancini", "Arancini (3)", Decimal("11.50"), MENU_URL, category="Small plates & salads"
    ),
    Product("marinara", "Marinara", Decimal("14.00"), MENU_URL, category="Red pizzas"),
    Product("diavola", "Diavola", Decimal("21.00"), MENU_URL, category="Red pizzas"),
]


def test_a_cheapest_combo_takes_the_cheapest_of_each_section() -> None:
    query = "a drink, a food and an appetiser for the lowest total price"
    assert [p.sku for p in suggest(query, MENU, 5)] == ["espresso", "marinara", "knots"]
    worded = (
        "help me combining a drink and a food with another appetiser in a way that results "
        "with a minimum of price to pay"
    )
    assert [p.sku for p in suggest(worded, MENU, 5)] == ["espresso", "marinara", "knots"]
    assert label(MENU[0]) == "Espresso (Drinks)"


def test_section_words_stand_for_their_synonyms() -> None:
    assert {"plate", "starter"} <= set(search_terms("an appetiser"))
    assert "drink" in search_terms("une boisson")
