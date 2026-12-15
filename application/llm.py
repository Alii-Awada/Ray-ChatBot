"""The LLM gateway: tier routing, fallback, token caps and usage accounting.

Every route is an ordered list of (provider, model). The gateway falls back to the
next route only if the current one fails *before producing any output*; once tokens
have streamed to a user, switching models mid-answer would produce a garbled reply,
so a mid-stream failure is surfaced instead.

Tiered routing with fallback before first output.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

from domain.llm import (
    ChatMessage,
    ChatOptions,
    ChatProvider,
    LLMError,
    ProviderUnavailableError,
    StreamEvent,
    Usage,
)

# ---- gateway -----------------------------------------------------------------------------------
logger = logging.getLogger("llm.gateway")


@dataclass(frozen=True)
class Route:
    provider: ChatProvider
    model: str


UsageHook = Callable[[str, Usage], None]


class LLMGateway:
    def __init__(
        self,
        tiers: dict[str, list[Route]],
        *,
        hard_max_output_tokens: int = 1024,
        on_usage: UsageHook | None = None,
    ) -> None:
        if not tiers:
            raise ValueError("at least one tier is required")
        for tier, routes in tiers.items():
            if not routes:
                raise ValueError(f"tier {tier!r} has no routes")
        self._tiers = tiers
        self._hard_cap = hard_max_output_tokens
        self._on_usage = on_usage

    def routes_for(self, tier: str) -> list[Route]:
        routes = self._tiers.get(tier)
        if routes is None:
            routes = self._tiers.get("standard") or next(iter(self._tiers.values()))
        return routes

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        tier: str,
        temperature: float,
        max_output_tokens: int,
        tools: list[dict[str, Any]] | None = None,
        tenant_id: str = "",
    ) -> AsyncIterator[StreamEvent]:
        capped = min(max_output_tokens, self._hard_cap)
        last_error: LLMError | None = None
        for route in self.routes_for(tier):
            options = ChatOptions(
                model=route.model, temperature=temperature, max_output_tokens=capped
            )
            produced = False
            try:
                async for event in route.provider.stream_chat(messages, options, tools):
                    produced = produced or event.kind != "done"
                    if event.kind == "done" and event.usage is not None and self._on_usage:
                        self._on_usage(tenant_id, event.usage)
                    yield event
                return
            except ProviderUnavailableError as exc:
                if produced:
                    raise
                last_error = exc
                logger.warning(
                    "llm_fallback",
                    extra={
                        "provider": route.provider.name,
                        "model": route.model,
                        "error": str(exc),
                    },
                )
        assert last_error is not None
        raise last_error
