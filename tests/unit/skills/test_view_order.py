from __future__ import annotations

import json

from application.skills.registry import SkillRegistry
from domain.skills.contract import OrderSnapshot, SkillContext
from infrastructure.skills.view_order import NO_ORDER_DATA, ViewOrderArgs, ViewOrderSkill

CONFIG = {"cart_url": "https://shop.example/order", "track_url": "https://shop.example/track"}
RAW = {
    "cart": [
        {"id": "latte", "name": "Latte", "price": 4.75, "qty": 2},
        {"id": "pancakes", "name": "Buttermilk Pancakes", "price": "12.00", "qty": 1},
    ],
    "orders": [
        {
            "number": "MY-12345",
            "placed_at": "2026-12-11T09:30:00Z",
            "mode": "pickup",
            "when": "asap",
            "status": "Preparing",
            "cancellable": True,
            "items": [{"id": "latte", "name": "Latte", "price": 4.75, "qty": 1}],
            "total": 5.46,
            "name": "Jane Doe",
            "address": "1 Main St",
        },
        {"number": "MY-54321", "status": "Cancelled", "items": []},
    ],
}


def _ctx(order: OrderSnapshot | None) -> SkillContext:
    return SkillContext(tenant_id="t1", config=CONFIG, order=order)


def _json(content: str) -> dict[str, object]:
    data: dict[str, object] = json.loads(content.split("(JSON):\n", 1)[1])
    return data


async def test_returns_the_cart_and_orders_as_json() -> None:
    result = await ViewOrderSkill().run(ViewOrderArgs(), _ctx(OrderSnapshot.parse(RAW)))
    data = _json(result.content)
    assert data["cart"] == {
        "items": [
            {"id": "latte", "name": "Latte", "qty": 2, "unit_price": "4.75", "line_total": "9.50"},
            {
                "id": "pancakes",
                "name": "Buttermilk Pancakes",
                "qty": 1,
                "unit_price": "12.00",
                "line_total": "12.00",
            },
        ],
        "item_count": 3,
        "subtotal_before_taxes": "21.50",
    }
    orders = data["orders"]
    assert isinstance(orders, list) and [o["number"] for o in orders] == ["MY-12345", "MY-54321"]
    assert orders[0]["status"] == "Preparing" and orders[0]["total"] == "5.46"
    assert orders[0]["tracking_page"] == "{{cite:1}}"
    assert [c.url for c in result.citations] == [
        "https://shop.example/order",
        "https://shop.example/track?n=MY-12345",
        "https://shop.example/track?n=MY-54321",
    ]
    assert result.sensitive  # visitor data: never cached or logged raw
    assert "Jane" not in result.content and "Main St" not in result.content


async def test_filters_one_order_and_reports_an_unknown_number() -> None:
    skill, ctx = ViewOrderSkill(), _ctx(OrderSnapshot.parse(RAW))
    one = _json((await skill.run(ViewOrderArgs(order_number="my-54321"), ctx)).content)
    assert [o["number"] for o in one["orders"]] == ["MY-54321"]  # type: ignore[union-attr]
    missing = _json((await skill.run(ViewOrderArgs(order_number="MY-99999"), ctx)).content)
    assert missing["order_not_found"] == "MY-99999" and missing["orders"] == []


async def test_without_a_snapshot_it_says_so_and_points_to_the_order_page() -> None:
    result = await ViewOrderSkill().run(ViewOrderArgs(), _ctx(None))
    assert result.content.startswith(NO_ORDER_DATA)
    assert [c.url for c in result.citations] == ["https://shop.example/order"]


def test_a_malformed_snapshot_is_dropped_not_an_error() -> None:
    assert OrderSnapshot.parse(None) is None
    assert OrderSnapshot.parse("nope") is None
    assert OrderSnapshot.parse({"cart": [{"id": "x", "name": "X", "price": -1, "qty": 1}]}) is None
    assert OrderSnapshot.parse({"cart": [{"id": "x", "name": "X", "price": 1, "qty": 0}]}) is None
    assert OrderSnapshot.parse({"cart": [{"id": "x"}] * 51}) is None
    assert OrderSnapshot.parse({}) == OrderSnapshot()


def test_is_read_only_and_loads_in_the_registry() -> None:
    assert ViewOrderSkill.side_effects is False
    SkillRegistry([ViewOrderSkill()])  # the registry refuses skills with side effects
