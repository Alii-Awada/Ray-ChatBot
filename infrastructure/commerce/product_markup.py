"""Reads products from a page's markup.

Convention: any element carrying ``data-name`` and ``data-price`` plus an id in
``data-sku``, ``data-product-id`` or ``data-id`` is a product, e.g. the menu's
``<button data-add data-id="classic-two-egg" data-name="Classic Two-Egg Breakfast"
data-price="13.50">``. Prices come from the site, so the bot quotes what the site charges.
"""

from __future__ import annotations

import logging

from bs4 import BeautifulSoup, Tag

from domain.commerce.products import Product, parse_price, valid_sku

logger = logging.getLogger("commerce.markup")

_ID_ATTRS = ("data-sku", "data-product-id", "data-id")
MAX_PRODUCTS_PER_PAGE = 500


def _attr(tag: Tag, name: str) -> str:
    value = tag.get(name)
    if isinstance(value, list):
        value = " ".join(value)
    return (value or "").strip()


def extract_products(html: str, url: str) -> list[Product]:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    found: dict[str, Product] = {}
    for tag in soup.find_all(True, attrs={"data-name": True, "data-price": True}):
        if not isinstance(tag, Tag):
            continue
        sku = next((v for a in _ID_ATTRS if (v := _attr(tag, a))), "")
        name = " ".join(_attr(tag, "data-name").split())[:200]
        price = parse_price(_attr(tag, "data-price"))
        if not valid_sku(sku) or not name or price is None:
            logger.debug("product_markup_skipped", extra={"url": url, "sku": sku[:64]})
            continue
        found.setdefault(sku, Product(sku=sku, name=name, price=price, url=url, page_title=title))
        if len(found) >= MAX_PRODUCTS_PER_PAGE:
            break
    return list(found.values())
