"""Plain-Python tool-calling loop.

One user turn = up to ``max_tool_rounds`` model calls that may request tools, then a
final call without tools that must answer. Every event is yielded so the API can stream
it over SSE. The strict-scope policy itself is the pure ``decide_outcome`` (domain); this
module only gathers what it needs (sources, the scope judge's verdict) and acts on it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from application.conversation.ports import TurnEvent
from application.conversation.prompt import (
    asks_about_own_order,
    build_system_prompt,
    is_off_topic_reply,
    not_found_reply,
    off_topic_reply,
    wants_to_order,
    wrap_tool_result,
)
from application.conversation.scope_judge import classify
from application.llm.gateway import LLMGateway
from application.skills.registry import SkillExecutionError, SkillRegistry
from domain.conversation.citations import SourceRegistry
from domain.conversation.guardrails import (
    Outcome,
    apply_guardrails,
    decide_outcome,
    out_of_scope,
    strip_citation_markers,
)
from domain.conversation.history import HistoryTurn
from domain.conversation.values import TokenUsage
from domain.llm.types import ChatMessage, ToolCall, Usage
from domain.skills.contract import (
    OrderSnapshot,
    ProductOffer,
    Skill,
    SkillContext,
    SkillResult,
)
from domain.tenancy.manifest import TenantManifest

logger = logging.getLogger("orchestrator")

_NO_ANSWER = "Sorry, I couldn't produce an answer. Please try rephrasing your question."


@dataclass
class _UsageTotals:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""
    rounds: int = 0
    tools_called: list[str] = field(default_factory=list)

    def add(self, usage: Usage | None) -> None:
        if usage is None:
            return
        self.prompt_tokens += usage.prompt_tokens
        self.completion_tokens += usage.completion_tokens
        self.model = usage.model


@dataclass
class _Round:
    text: list[str] = field(default_factory=list)
    held: list[str] = field(default_factory=list)
    calls: list[ToolCall] = field(default_factory=list)


@dataclass
class _Turn:
    """State of one user turn, shared by its model rounds and tool calls."""

    manifest: TenantManifest
    skills: list[Skill]
    messages: list[ChatMessage]
    sources: SourceRegistry = field(default_factory=SourceRegistry)
    totals: _UsageTotals = field(default_factory=_UsageTotals)
    products: dict[str, ProductOffer] = field(default_factory=dict)  # by sku, first wins
    order: OrderSnapshot | None = None  # cart and orders the website shared, if any

    @property
    def has_sources(self) -> bool:
        return len(self.sources) > 0


def _query(user_message: str, history: list[HistoryTurn]) -> str:
    """Query for a forced site search; a short follow-up gets the previous question too."""
    query = user_message.strip()
    if len(query) < 40:
        previous = next((h.content for h in reversed(history) if h.role == "user"), "")
        query = f"{previous} {query}".strip()
    return query[:300]


class Orchestrator:
    def __init__(
        self,
        gateway: LLMGateway,
        registry: SkillRegistry,
        *,
        max_tool_rounds: int = 3,
        max_tool_calls_per_round: int = 4,
    ) -> None:
        self._gateway = gateway
        self._registry = registry
        self._max_rounds = max_tool_rounds
        self._max_calls = max_tool_calls_per_round

    async def run_turn(
        self,
        manifest: TenantManifest,
        history: list[HistoryTurn],
        user_message: str,
        *,
        order: OrderSnapshot | None = None,
    ) -> AsyncIterator[TurnEvent]:
        # Widget visitors are anonymous: skills that need a signed-in user stay hidden.
        skills = self._registry.available(
            enabled=manifest.skills.enabled_names(), user_id=None, scopes=[]
        )
        tools = [SkillRegistry.tool_spec(s) for s in skills]
        turn = _Turn(
            manifest,
            skills,
            messages=[
                ChatMessage(
                    role="system", content=build_system_prompt(manifest, [s.name for s in skills])
                ),
                *(
                    ChatMessage(role=h.role, content=strip_citation_markers(h.content))
                    for h in history
                ),
                ChatMessage(role="user", content=user_message),
            ],
            order=order,
        )
        answer_parts: list[str] = []
        strict = manifest.persona.strict_scope
        # Strict scope: until a tool has returned website content, text is held back
        # instead of streamed, so an off-topic answer from the model's own knowledge
        # (code, trivia...) never reaches the widget, not even for a moment.
        held: list[str] = []

        for round_no in range(self._max_rounds + 1):
            final_round = round_no == self._max_rounds or not tools
            live = not strict or turn.has_sources
            if live and held:
                yield TurnEvent(kind="token", text="".join(held))
                held.clear()
            rnd = _Round()
            async for event in self._stream_round(turn, None if final_round else tools, live, rnd):
                yield event
            held.extend(rnd.held)
            answer_parts.extend(rnd.text)
            if not rnd.calls or final_round:
                break

            calls = rnd.calls[: self._max_calls]
            turn.messages.append(
                ChatMessage(role="assistant", content="".join(rnd.text), tool_calls=calls)
            )
            for call in calls:
                yield TurnEvent(kind="tool", tool=call.name)
            await self._run_calls(turn, calls)

        answer = "".join(answer_parts).strip() or _NO_ANSWER
        outcome: Outcome = "answer"
        if strict:
            outcome = await self._scope_outcome(turn, history, user_message, answer)
            if outcome == "not_found":
                # A site question answered without site content is not trusted. If the model
                # skipped the search, run it here and answer again from its results.
                rnd = _Round()
                async for event in self._search_and_answer(turn, history, user_message, rnd):
                    yield event
                retry = "".join(rnd.text).strip()
                if retry and not out_of_scope(retry, has_sources=True):
                    answer, outcome = retry, "answer"
                    held.clear()
        if outcome == "off_topic":
            answer = off_topic_reply(manifest, user_message)
            held = [answer]
        elif outcome == "not_found":
            answer = not_found_reply(manifest, user_message)
            held = [answer]
        if held:
            yield TurnEvent(kind="token", text="".join(held))
        if outcome == "answer" and not turn.products:
            # Small models sometimes answer an order request without suggest_items; the
            # visitor still gets the "Add to order" card (the products are only offered).
            async for event in self._offer_products(turn, user_message):
                yield event
        if outcome == "answer" and turn.products:
            yield TurnEvent(kind="products", products=tuple(turn.products.values()))
        guarded = apply_guardrails(answer, turn.sources, manifest.allowed_hosts())
        if guarded.removed_citations or guarded.removed_links:
            logger.warning(
                "guardrail_modified_answer",
                extra={
                    "removed_citations": guarded.removed_citations,
                    "removed_links": len(guarded.removed_links),
                },
            )
        totals = turn.totals
        logger.info(
            "turn_complete",
            extra={
                "rounds": totals.rounds,
                "tools": totals.tools_called,
                "prompt_tokens": totals.prompt_tokens,
                "completion_tokens": totals.completion_tokens,
                "model": totals.model,
                "grounded": guarded.grounded,
                "outcome": outcome,
                "products": len(turn.products) if outcome == "answer" else 0,
                "manifest_version": manifest.version,
            },
        )
        yield TurnEvent(
            kind="final",
            result=guarded,
            usage=TokenUsage(
                model=totals.model,
                prompt_tokens=totals.prompt_tokens,
                completion_tokens=totals.completion_tokens,
            ),
        )

    async def _scope_outcome(
        self, turn: _Turn, history: list[HistoryTurn], user_message: str, answer: str
    ) -> Outcome:
        """``decide_outcome``, asking the scope judge when the answer has no sources."""
        if (
            self._order_question(turn, user_message)
            and "view_order" not in turn.totals.tools_called
        ):
            # A question about the visitor's own cart or order that the model answered (or,
            # small models do, refused) without reading it: read it and answer from it.
            logger.warning("order_question_without_view_order")
            return "not_found"
        refused = is_off_topic_reply(turn.manifest, answer)
        decision = decide_outcome(answer, has_sources=turn.has_sources, model_refused=refused)
        if decision.outcome == "ask_judge":
            previous = next((h.content for h in reversed(history) if h.role == "assistant"), "")
            verdict = await classify(self._gateway, turn.manifest, user_message, previous)
            decision = decide_outcome(
                answer, has_sources=False, model_refused=refused, verdict=verdict
            )
        if decision.reason:
            logger.warning(decision.reason, extra={"chars": len(answer)})
        return decision.outcome

    async def _offer_products(self, turn: _Turn, user_message: str) -> AsyncIterator[TurnEvent]:
        """Run ``suggest_items`` on an order request the model answered without it."""
        offered = any(s.name == "suggest_items" for s in turn.skills)
        if not offered or "suggest_items" in turn.totals.tools_called:
            return
        if not wants_to_order(user_message) or self._order_question(turn, user_message):
            return
        call = ToolCall(name="suggest_items", arguments={"query": user_message[:200]})
        yield TurnEvent(kind="tool", tool=call.name)
        await self._run_calls(turn, [call])

    @staticmethod
    def _order_question(turn: _Turn, user_message: str) -> bool:
        """The visitor asks about their own cart or order and ``view_order`` can answer."""
        offered = any(s.name == "view_order" for s in turn.skills)
        return offered and asks_about_own_order(user_message)

    async def _search_and_answer(
        self, turn: _Turn, history: list[HistoryTurn], user_message: str, rnd: _Round
    ) -> AsyncIterator[TurnEvent]:
        """Run the tool the model skipped, then answer again into ``rnd``: ``view_order``
        for a question about the visitor's own cart or order, else ``site_search``."""
        call: ToolCall
        if self._order_question(turn, user_message):
            if "view_order" in turn.totals.tools_called:
                return
            call = ToolCall(name="view_order", arguments={})
        else:
            searchable = any(s.name == "site_search" for s in turn.skills)
            if not searchable or "site_search" in turn.totals.tools_called:
                return
            query = _query(user_message, history)
            call = ToolCall(name="site_search", arguments={"query": query})
        turn.messages.append(ChatMessage(role="assistant", content="", tool_calls=[call]))
        yield TurnEvent(kind="tool", tool=call.name)
        await self._run_calls(turn, [call])
        if turn.has_sources:
            async for event in self._stream_round(turn, None, True, rnd):
                yield event

    async def _stream_round(
        self, turn: _Turn, tools: list[dict[str, Any]] | None, live: bool, rnd: _Round
    ) -> AsyncIterator[TurnEvent]:
        """One model call. Tokens are streamed when ``live``, else kept in ``rnd.held``."""
        model = turn.manifest.model
        async for event in self._gateway.stream_chat(
            turn.messages,
            tier=model.tier,
            temperature=model.temperature,
            max_output_tokens=model.max_output_tokens,
            tools=tools,
            tenant_id=turn.manifest.tenant_id,
        ):
            if event.kind == "token":
                rnd.text.append(event.text)
                if live:
                    yield TurnEvent(kind="token", text=event.text)
                else:
                    rnd.held.append(event.text)
            elif event.kind == "tool_calls":
                rnd.calls.extend(event.tool_calls)
            elif event.kind == "done":
                turn.totals.add(event.usage)
        turn.totals.rounds += 1

    async def _run_calls(self, turn: _Turn, calls: list[ToolCall]) -> None:
        """Run tool calls in parallel and append their numbered, wrapped results."""
        results = await asyncio.gather(*(self._run_tool(turn, call) for call in calls))
        for call, (content, result) in zip(calls, results, strict=True):
            turn.totals.tools_called.append(call.name)
            rendered = turn.sources.render(result) if result is not None else content
            for offer in result.products if result is not None else ():
                turn.products.setdefault(offer.sku, offer)
            turn.messages.append(
                ChatMessage(
                    role="tool", tool_name=call.name, content=wrap_tool_result(call.name, rendered)
                )
            )

    async def _run_tool(self, turn: _Turn, call: ToolCall) -> tuple[str, SkillResult | None]:
        ctx = SkillContext(
            tenant_id=turn.manifest.tenant_id,
            config=turn.manifest.skills.block(call.name),
            order=turn.order,
        )
        try:
            result, _trace = await self._registry.call(
                call.name, call.arguments, ctx, allowed=turn.skills
            )
        except SkillExecutionError as exc:
            return f"ERROR: {exc}", None
        return "", result
