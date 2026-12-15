"""view_order: the visitor's cart and recent orders, as a JSON object.

Read-only. The website keeps its cart and orders in the visitor's browser; when the site
shares them, the widget sends a snapshot with every message, so each call sees the cart as
it is right now, including changes the visitor just made. The skill only reads that
snapshot (``SkillContext.order``): it cannot see or change anything on the server, and the
data is the visitor's own, not verified by the business.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, ClassVar
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field

from domain.skills.contract import (
    CartLine,
    Citation,
    OrderSnapshot,
    PlacedOrder,
    SkillContext,
    SkillResult,
    cite,
)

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
