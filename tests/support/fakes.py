"""Test doubles for the chat API: a scripted LLM provider, a fixed retriever and catalog."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Sequence
from decimal import Decimal
from typing import Any

from domain.commerce import Product
from domain.knowledge import RetrievedChunk
from domain.llm import ChatMessage, ChatOptions, StreamEvent, ToolCall, Usage

Script = Callable[[list[ChatMessage], list[dict[str, Any]] | None], list[StreamEvent]]


def say(text: str) -> list[StreamEvent]:
    """Stream ``text`` in small pieces, like a real model."""
    pieces = [text[i : i + 7] for i in range(0, len(text), 7)]
    return [StreamEvent(kind="token", text=p) for p in pieces] + [
        StreamEvent(kind="done", usage=Usage(prompt_tokens=10, completion_tokens=len(pieces)))
    ]


def call(name: str, **arguments: Any) -> list[StreamEvent]:
    return [
        StreamEvent(kind="tool_calls", tool_calls=[ToolCall(name=name, arguments=arguments)]),
        StreamEvent(kind="done", usage=Usage(prompt_tokens=10, completion_tokens=3)),
    ]


class ScriptedProvider:
    """Each chat call returns the next script step (a list of events or a callable)."""

    name = "scripted"

    def __init__(self, steps: list[list[StreamEvent] | Script]) -> None:
        self.steps = list(steps)
        self.requests: list[tuple[list[ChatMessage], list[dict[str, Any]] | None]] = []

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        options: ChatOptions,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        self.requests.append((list(messages), tools))
        if not self.steps:
            raise AssertionError("ScriptedProvider ran out of steps")
        step = self.steps.pop(0)
        events = step(messages, tools) if callable(step) else step
        for event in events:
            if event.kind == "done" and event.usage is not None:
                event = event.model_copy(
                    update={"usage": event.usage.model_copy(update={"model": options.model})}
                )
            yield event


class FakeRetriever:
    """``Retriever`` returning fixed hits (at most ``top_k``); records every search."""

    def __init__(self, hits: list[RetrievedChunk]) -> None:
        self.hits = hits
        self.calls: list[tuple[str, str, int]] = []

    async def search(self, tenant_id: str, query: str, *, top_k: int = 5) -> list[RetrievedChunk]:
        self.calls.append((tenant_id, query, top_k))
        return self.hits[:top_k]

    @property
    def queries(self) -> list[tuple[str, str]]:
        return [(tenant, query) for tenant, query, _ in self.calls]


MENU_URL = "https://www.acme-store.example/menu"


def menu_products(url: str = MENU_URL) -> list[Product]:
    return [
        Product("classic-two-egg", "Classic Two-Egg Breakfast", Decimal("13.50"), url, "Menu"),
        Product("buttermilk-pancakes", "Buttermilk Pancakes", Decimal("12.00"), url, "Menu"),
        Product("latte", "Latte", Decimal("4.75"), url, "Menu"),
    ]


class FakeCatalog:
    """``ProductCatalog`` over fixed products (plain substring match); records searches."""

    def __init__(self, products: list[Product] | None = None) -> None:
        self.products = menu_products() if products is None else products
        self.calls: list[tuple[str, list[str]]] = []

    async def search(self, tenant_id: str, terms: Sequence[str], limit: int) -> list[Product]:
        self.calls.append((tenant_id, list(terms)))
        hits = [
            p
            for p in self.products
            if any(
                t in p.name.lower() or t in p.category.lower() or t == p.sku.lower() for t in terms
            )
        ]
        return hits[:limit]

    async def priced_at_most(self, tenant_id: str, max_price: Decimal, limit: int) -> list[Product]:
        self.calls.append((tenant_id, [f"<={max_price}"]))
        cheap = sorted(
            (p for p in self.products if p.price <= max_price), key=lambda p: (p.price, p.name)
        )
        return cheap[:limit]
