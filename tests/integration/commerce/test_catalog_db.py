"""The product catalog against real Postgres: indexing, search, pruning, tenant isolation."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from application.commerce import ProductIndexer
from application.knowledge import IngestionPipeline
from domain.knowledge import FetchedPage, Section, chunk_sections
from infrastructure.commerce import PgProductCatalog, extract_products
from infrastructure.knowledge import ChunkStore, clean_html
from tests.support.factories import TEST_EMBED_DIM, make_manifest

pytestmark = pytest.mark.db


def menu_page(origin: str, latte_price: str) -> FetchedPage:
    html = f"""<html><head><title>Menu</title></head><body><main>
    <h1>Menu</h1><p>Breakfast all day. Latte {latte_price}. Buttermilk pancakes 12.00.</p>
    <button data-add data-id="latte" data-name="Latte" data-price="{latte_price}">Add</button>
    <button data-add data-id="buttermilk-pancakes" data-name="Buttermilk Pancakes"
            data-price="12.00">Add</button>
    </main></body></html>"""
    return FetchedPage(url=f"{origin}/menu", html=html)


async def test_products_are_indexed_searched_and_isolated_per_tenant(
    db: Any, embedder: Any
) -> None:
    catalog = PgProductCatalog(db)
    pipeline = IngestionPipeline(
        None,  # type: ignore[arg-type]  # index_pages never crawls
        ChunkStore(db),
        embedder,
        clean_html,
        observers=[ProductIndexer(extract_products, catalog)],
    )
    a, b = make_manifest("tenant-a"), make_manifest("tenant-b")
    await pipeline.index_pages(a, [menu_page(a.allowed_origins[0], "4.75")])
    await pipeline.index_pages(b, [menu_page(b.allowed_origins[0], "9.99")])

    found = await catalog.search("tenant-a", ["latte"], 10)
    assert [(p.sku, p.price, p.url) for p in found] == [
        ("latte", Decimal("4.75"), f"{a.allowed_origins[0]}/menu")
    ]
    assert (await catalog.search("tenant-b", ["latte"], 10))[0].price == Decimal("9.99")
    assert {p.sku for p in await catalog.search("tenant-a", ["pancake", "latte"], 10)} == {
        "latte",
        "buttermilk-pancakes",
    }
    assert await catalog.search("tenant-a", ["100%_"], 10) == []  # LIKE wildcards are literal
    cheap = await catalog.priced_at_most("tenant-a", Decimal("12.00"), 10)
    assert [(p.sku, p.price) for p in cheap] == [
        ("latte", Decimal("4.75")),
        ("buttermilk-pancakes", Decimal("12.00")),
    ]
    assert await catalog.priced_at_most("tenant-b", Decimal("5.00"), 10) == []  # 9.99 there


async def test_products_follow_their_page(db: Any) -> None:
    store, catalog = ChunkStore(db), PgProductCatalog(db)
    url = "https://a.example/menu"
    page = menu_page("https://a.example", "4.75")
    # A page that is not a stored document keeps no products.
    assert (
        await catalog.replace_page_products("tenant-a", url, extract_products(page.html, url)) == 0
    )

    chunks = chunk_sections([Section(("Menu",), "Latte and pancakes.")])
    await store.upsert_document(
        "tenant-a",
        url=url,
        title="Menu",
        language="en",
        doc_hash="h",
        chunks=chunks,
        embeddings=[[0.1] * TEST_EMBED_DIM for _ in chunks],
        embedding_model="m",
    )
    assert (
        await catalog.replace_page_products("tenant-a", url, extract_products(page.html, url)) == 2
    )
    # Re-indexing replaces the page's products; pruning the page removes them.
    await catalog.replace_page_products("tenant-a", url, extract_products(page.html, url)[:1])
    assert len(await catalog.search("tenant-a", ["latte", "pancake"], 10)) == 1
    await store.delete_documents_not_in("tenant-a", [])
    assert await catalog.search("tenant-a", ["latte"], 10) == []
