"""Presentation tests for the HTTP API: real FastAPI app + real Postgres/pgvector, scripted LLM.

Covers the session flow, SSE chat with citations, feedback, origin binding, rate
limiting, the conversations REST API, and cross-user / cross-tenant isolation at the
HTTP layer.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio

from application.conversation import Orchestrator
from application.knowledge import HybridRetriever
from application.llm import LLMGateway, Route
from application.skills import SkillRegistry
from application.tenancy import TenantRegistry
from domain.knowledge import Section, chunk_sections
from infrastructure.commerce import PgProductCatalog, extract_products
from infrastructure.configuration import Settings
from infrastructure.dependency_injection import (
    AppServices,
    build_conversation_deps,
)
from infrastructure.knowledge import ChunkStore
from infrastructure.shared import InMemoryRateLimiter
from infrastructure.skills import (
    HandoffSkill,
    PageNavigatorSkill,
    SiteSearchSkill,
    SuggestItemsSkill,
    ViewOrderSkill,
)
from infrastructure.tenancy import SessionIssuer
from presentation.http import create_app, provided_services
from tests.support.factories import make_manifest
from tests.support.fakes import ScriptedProvider, call, say

pytestmark = pytest.mark.db

A = make_manifest("acme-store")
B = make_manifest("beta-shop")
CAFE = make_manifest(
    "cafe-shop",
    skills={
        "site_search": {"enabled": True, "min_similarity": 0.3},
        "suggest_items": {"enabled": True, "checkout_url": "https://www.cafe-shop.example/order"},
        "view_order": {
            "enabled": True,
            "cart_url": "https://www.cafe-shop.example/order",
            "track_url": "https://www.cafe-shop.example/track",
        },
    },
)
CAFE_ORIGIN = CAFE.allowed_origins[0]
A_ORIGIN = A.allowed_origins[0]
B_ORIGIN = B.allowed_origins[0]
SECRET = "x" * 48


def parse_sse(body: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


class Harness:
    def __init__(self, client: httpx.AsyncClient, provider: ScriptedProvider, db: Any) -> None:
        self.client = client
        self.provider = provider
        self.db = db

    async def api(
        self, method: str, path: str, token: str, origin: str = A_ORIGIN, **kw: Any
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}", "Origin": origin}
        url = f"/api/conversations{path}"
        return await self.client.request(method, url, headers=headers, **kw)

    async def session(self, manifest: Any = A, origin: str = A_ORIGIN) -> httpx.Response:
        return await self.client.post(
            "/v1/session", json={"widget_key": manifest.widget_key}, headers={"Origin": origin}
        )

    async def token(self, manifest: Any = A, origin: str = A_ORIGIN) -> str:
        resp = await self.session(manifest, origin)
        assert resp.status_code == 200, resp.text
        return str(resp.json()["session_token"])

    async def chat(
        self, token: str, message: str, origin: str = A_ORIGIN, order: Any = None
    ) -> httpx.Response:
        body: dict[str, Any] = {"message": message}
        if order is not None:
            body["order"] = order
        return await self.client.post(
            "/v1/chat",
            json=body,
            headers={"Authorization": f"Bearer {token}", "Origin": origin},
        )


@pytest_asyncio.fixture
async def harness(db: Any, embedder: Any) -> AsyncIterator[Harness]:
    store = ChunkStore(db)
    for manifest, text in [
        (A, "Acme returns: you can return unworn items within 30 days for a refund."),
        (B, "BETA-SECRET returns: 14 days, store credit only."),
    ]:
        chunks = chunk_sections([Section(("Returns",), text)])
        await store.upsert_document(
            manifest.tenant_id,
            url=f"{manifest.allowed_origins[0]}/returns",
            title="Returns policy",
            language="en",
            doc_hash="h",
            chunks=chunks,
            embeddings=await embedder.embed([f"Returns policy\n\n{c.text}" for c in chunks]),
            embedding_model=embedder.model,
        )
    # The same product id on two tenants' menus, at different prices.
    catalog = PgProductCatalog(db)
    for manifest, price in [(A, "1.00"), (CAFE, "4.75")]:
        origin = manifest.allowed_origins[0]
        menu = f"{origin}/menu"
        chunks = chunk_sections([Section(("Menu",), f"Latte {price}.")])
        await store.upsert_document(
            manifest.tenant_id,
            url=menu,
            title="Menu",
            language="en",
            doc_hash="h",
            chunks=chunks,
            embeddings=await embedder.embed([f"Menu\n\n{c.text}" for c in chunks]),
            embedding_model=embedder.model,
        )
        html = f'<title>Menu</title><button data-id="latte" data-name="Latte" data-price="{price}">'
        await catalog.replace_page_products(manifest.tenant_id, menu, extract_products(html, menu))
    provider = ScriptedProvider([])
    registry = SkillRegistry(
        [
            SiteSearchSkill(HybridRetriever(store, embedder)),
            PageNavigatorSkill(),
            SuggestItemsSkill(catalog),
            ViewOrderSkill(),
            HandoffSkill(),
        ]
    )
    settings = Settings(session_secret=SECRET, database_url="unused", history_turns=3)  # type: ignore[arg-type]
    tenants = TenantRegistry({A.tenant_id: A, B.tenant_id: B, CAFE.tenant_id: CAFE})
    orchestrator = Orchestrator(LLMGateway({"standard": [Route(provider, "m")]}), registry)
    services = AppServices(
        settings=settings,
        tenants=tenants,
        sessions=SessionIssuer(SECRET, 600),
        limiter=InMemoryRateLimiter(),
        conversation_deps=build_conversation_deps(settings, db, tenants, orchestrator),
        db=db,
    )
    app = create_app(provided_services(services))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://api.test") as client:
            yield Harness(client, provider, db)


async def test_session_requires_allowed_origin(harness: Harness) -> None:
    assert (await harness.session(origin="https://evil.example")).status_code == 403
    assert (await harness.session(A, origin=B_ORIGIN)).status_code == 403
    resp = await harness.session()
    assert resp.status_code == 200
    assert resp.json()["branding"]["bot_name"] == "Assistant"
    assert resp.headers["access-control-allow-origin"] == A_ORIGIN


async def test_branding_is_origin_bound_and_creates_nothing(harness: Harness) -> None:
    async def branding(manifest: Any = A, origin: str = A_ORIGIN) -> httpx.Response:
        return await harness.client.get(
            "/v1/branding", params={"widget_key": manifest.widget_key}, headers={"Origin": origin}
        )

    assert (await branding(origin="https://evil.example")).status_code == 403
    assert (await branding(A, origin=B_ORIGIN)).status_code == 403
    resp = await branding()
    assert resp.status_code == 200
    assert resp.json() == {"branding": A.branding.model_dump()}
    assert resp.headers["access-control-allow-origin"] == A_ORIGIN
    async with harness.db.tenant_tx(A.tenant_id) as conn:
        assert await conn.fetchval("SELECT count(*) FROM conversations") == 0


async def test_chat_streams_grounded_answer_and_feedback(harness: Harness) -> None:
    harness.provider.steps = [
        call("site_search", query="return window for unworn items"),
        say("You can return unworn items within 30 days [1]."),
    ]
    token = await harness.token()
    resp = await harness.chat(token, "How long do I have to return something?")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(resp.text)
    kinds = [k for k, _ in events]
    assert kinds[0] == "status" and kinds[-1] == "final" and "token" in kinds
    final = events[-1][1]
    assert final["grounded"] is True
    assert final["citations"] == [{"n": 1, "title": "Returns policy", "url": f"{A_ORIGIN}/returns"}]

    fb = await harness.client.post(
        "/v1/feedback",
        json={"message_id": final["message_id"], "rating": -1, "comment": "too short"},
        headers={"Authorization": f"Bearer {token}", "Origin": A_ORIGIN},
    )
    assert fb.status_code == 204

    # Next turn includes stored history (without citation markers).
    # No sources, so the scope judge runs, then a forced site search (answered from it,
    # if it finds anything). Only the turn's first request matters here.
    harness.provider.steps = [say("Yes."), say("STORE"), say("Yes [1].")]
    first = len(harness.provider.requests)
    await harness.chat(token, "Even sale items?")
    sent = [m.content for m in harness.provider.requests[first][0][1:]]
    assert sent == [
        "How long do I have to return something?",
        "You can return unworn items within 30 days .",
        "Even sale items?",
    ]


async def test_tenant_a_never_sees_tenant_b_content(harness: Harness) -> None:
    harness.provider.steps = [
        call("site_search", query="BETA-SECRET store credit 14 days"),
        say("ok"),
        say("STORE"),  # scope judge, in case nothing was found
    ]
    await harness.chat(await harness.token(), "What is BETA-SECRET?")
    tool_msg = harness.provider.requests[1][0][-1].content
    assert "BETA-SECRET" not in tool_msg
    assert "14 days" not in tool_msg and "beta-shop" not in tool_msg


async def test_session_token_cannot_cross_tenants_or_conversations(harness: Harness) -> None:
    harness.provider.steps = [say("Hi [1]."), say("CHAT")]
    token_a = await harness.token()
    resp = await harness.chat(token_a, "hi")
    message_id = parse_sse(resp.text)[-1][1]["message_id"]

    # Token issued for A's origin is useless from B's origin.
    assert (await harness.chat(token_a, "hi", origin=B_ORIGIN)).status_code == 403
    # Another session (even same tenant) cannot rate A's message.
    token_a2 = await harness.token()
    fb = await harness.client.post(
        "/v1/feedback",
        json={"message_id": message_id, "rating": 1},
        headers={"Authorization": f"Bearer {token_a2}", "Origin": A_ORIGIN},
    )
    assert fb.status_code == 404
    token_b = await harness.token(B, B_ORIGIN)
    fb = await harness.client.post(
        "/v1/feedback",
        json={"message_id": message_id, "rating": 1},
        headers={"Authorization": f"Bearer {token_b}", "Origin": B_ORIGIN},
    )
    assert fb.status_code == 404


async def test_auth_and_validation_errors(harness: Harness) -> None:
    assert (await harness.chat("garbage", "hi")).status_code == 401
    forged = SessionIssuer("y" * 48, 600)
    from domain.tenancy import SessionClaims  # only this test forges tokens

    bad = forged.issue(SessionClaims("acme-store", uuid.uuid4(), A_ORIGIN, 1, uuid.uuid4()))
    assert (await harness.chat(bad, "hi")).status_code == 401
    token = await harness.token()
    assert (await harness.chat(token, "   ")).status_code == 422
    assert (await harness.chat(token, "x" * 5000)).status_code == 413


async def test_rate_limit(harness: Harness) -> None:
    limit = A.limits.requests_per_minute_per_ip
    responses = [await harness.session() for _ in range(limit + 1)]
    assert [r.status_code for r in responses[:limit]] == [200] * limit
    assert responses[-1].status_code == 429
    assert responses[-1].json() == {"detail": "rate limit exceeded", "code": "rate_limited"}


async def test_cors_preflight(harness: Harness) -> None:
    ok = await harness.client.options(
        "/v1/chat", headers={"Origin": A_ORIGIN, "Access-Control-Request-Method": "POST"}
    )
    assert ok.status_code == 204 and ok.headers["access-control-allow-origin"] == A_ORIGIN
    bad = await harness.client.options(
        "/v1/chat",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert bad.status_code == 403


async def test_llm_failure_becomes_sse_error(harness: Harness) -> None:
    from domain.llm import ProviderUnavailableError

    def boom(messages: Any, tools: Any) -> Any:
        raise ProviderUnavailableError("down")

    harness.provider.steps = [boom]
    resp = await harness.chat(await harness.token(), "hi")
    assert parse_sse(resp.text)[-1][0] == "error"


# ---- conversations REST API ----------------------------------------------------------


async def test_conversation_lifecycle(harness: Harness) -> None:
    token = await harness.token()
    created = await harness.api("POST", "", token)
    assert created.status_code == 201, created.text
    conv = created.json()
    assert conv["status"] == "active" and conv["message_count"] == 0
    cid = conv["id"]

    listed = (await harness.api("GET", "", token)).json()["items"]
    assert cid in [c["id"] for c in listed] and len(listed) == 2  # + the session's own

    harness.provider.steps = [
        call("site_search", query="return window for unworn items"),
        say("You can return unworn items within 30 days [1]."),
    ]
    resp = await harness.api("POST", f"/{cid}/messages", token, json={"content": "Returns?"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    kind, final = parse_sse(resp.text)[-1]
    assert kind == "final" and final["grounded"] is True

    msgs = (await harness.api("GET", f"/{cid}/messages", token)).json()["items"]
    assert [(m["seq"], m["role"], m["status"]) for m in msgs] == [
        (1, "user", "complete"),
        (2, "assistant", "complete"),
    ]
    assert msgs[1]["id"] == final["message_id"]
    assert msgs[1]["citations"] == [
        {"n": 1, "title": "Returns policy", "url": f"{A_ORIGIN}/returns"}
    ]
    # Replies in a REST-created conversation can be rated, on both APIs.
    rated = await harness.api(
        "POST", f"/{cid}/messages/{final['message_id']}/feedback", token, json={"rating": 1}
    )
    assert rated.status_code == 204, rated.text
    widget = await harness.client.post(
        "/v1/feedback",
        json={"conversation_id": cid, "message_id": final["message_id"], "rating": -1},
        headers={"Authorization": f"Bearer {token}", "Origin": A_ORIGIN},
    )
    assert widget.status_code == 204, widget.text
    question = await harness.api(
        "POST", f"/{cid}/messages/{msgs[0]['id']}/feedback", token, json={"rating": 1}
    )
    assert question.status_code == 404
    async with harness.db.tenant_tx(A.tenant_id) as conn:
        rating = await conn.fetchval(
            "SELECT rating FROM feedback WHERE message_id = $1", uuid.UUID(final["message_id"])
        )
    assert rating == -1
    page = (await harness.api("GET", f"/{cid}/messages?before=2", token)).json()["items"]
    assert [m["seq"] for m in page] == [1]
    assert (await harness.api("GET", f"/{cid}", token)).json()["message_count"] == 2

    async with harness.db.tenant_tx(A.tenant_id) as conn:
        usage = await conn.fetch(
            "SELECT model, prompt_tokens FROM token_usage WHERE message_id = $1",
            uuid.UUID(final["message_id"]),
        )
    assert len(usage) == 1 and usage[0]["model"] == "m" and usage[0]["prompt_tokens"] > 0

    archived = await harness.api("POST", f"/{cid}/archive", token)
    assert archived.status_code == 200 and archived.json()["status"] == "archived"
    blocked = await harness.api("POST", f"/{cid}/messages", token, json={"content": "more?"})
    assert blocked.status_code == 409 and blocked.json()["code"] == "conversation_archived"
    assert (await harness.api("POST", f"/{cid}/archive", token)).status_code == 409

    assert (await harness.api("DELETE", f"/{cid}", token)).status_code == 204
    assert (await harness.api("GET", f"/{cid}", token)).status_code == 404
    assert (await harness.api("GET", f"/{cid}/messages", token)).status_code == 404


async def test_conversations_are_private_to_their_visitor_and_tenant(harness: Harness) -> None:
    harness.provider.steps = [say("Hi [1]."), say("CHAT")]
    owner = await harness.token()
    cid = (await harness.api("POST", "", owner)).json()["id"]
    sent = await harness.api("POST", f"/{cid}/messages", owner, json={"content": "hi"})
    reply_id = parse_sse(sent.text)[-1][1]["message_id"]

    same_tenant = await harness.token()
    other_tenant = await harness.token(B, B_ORIGIN)
    # Another visitor's conversation must look exactly like one that does not exist.
    missing = await harness.api("GET", f"/{uuid.uuid4()}", same_tenant)
    assert missing.status_code == 404
    for token, origin in ((same_tenant, A_ORIGIN), (other_tenant, B_ORIGIN)):
        for method, path, body in (
            ("GET", f"/{cid}", None),
            ("GET", f"/{cid}/messages", None),
            ("POST", f"/{cid}/messages", {"content": "let me in"}),
            ("POST", f"/{cid}/archive", None),
            ("DELETE", f"/{cid}", None),
            ("POST", f"/{cid}/messages/{reply_id}/feedback", {"rating": 1}),
        ):
            resp = await harness.api(method, path, token, origin, json=body)
            assert resp.status_code == 404, (method, path, resp.status_code)
            assert resp.json() == missing.json(), (method, path, resp.json())
        widget = await harness.client.post(
            "/v1/feedback",
            json={"conversation_id": cid, "message_id": reply_id, "rating": 1},
            headers={"Authorization": f"Bearer {token}", "Origin": origin},
        )
        assert widget.status_code == 404 and widget.json() == missing.json()
        listed = (await harness.api("GET", "", token, origin)).json()["items"]
        assert cid not in [c["id"] for c in listed]
    # Nothing the intruders tried changed the owner's conversation.
    msgs = (await harness.api("GET", f"/{cid}/messages", owner)).json()["items"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    # The token stays bound to its origin on this API too.
    assert (await harness.api("GET", "", owner, B_ORIGIN)).status_code == 403
    assert (await harness.client.get("/api/conversations")).status_code == 401


async def test_failed_reply_leaves_the_user_message_flagged(harness: Harness) -> None:
    from domain.llm import ProviderUnavailableError

    def boom(messages: Any, tools: Any) -> Any:
        raise ProviderUnavailableError("down")

    token = await harness.token()
    cid = (await harness.api("POST", "", token)).json()["id"]
    harness.provider.steps = [boom]
    resp = await harness.api("POST", f"/{cid}/messages", token, json={"content": "anyone?"})
    kind, data = parse_sse(resp.text)[-1]
    assert kind == "error"
    msgs = (await harness.api("GET", f"/{cid}/messages", token)).json()["items"]
    assert [(m["role"], m["status"]) for m in msgs] == [("user", "failed")]
    assert data["user_message_id"] == msgs[0]["id"]


async def test_health_and_readiness(harness: Harness) -> None:
    assert (await harness.client.get("/healthz")).json() == {"status": "ok"}
    ready = await harness.client.get("/readyz")  # the harness has a database but no Ollama
    assert ready.status_code == 503
    assert ready.json() == {"detail": {"db": True, "llm": False}}


async def test_chat_offers_products_for_the_sites_own_cart(harness: Harness) -> None:
    harness.provider.steps = [
        call("suggest_items", query="latte"),
        say("A latte is $4.75 [1]. Click 'Add to order', then Checkout."),
    ]
    token = await harness.token(CAFE, CAFE_ORIGIN)
    resp = await harness.chat(token, "I'd like a latte", origin=CAFE_ORIGIN)
    events = parse_sse(resp.text)
    kinds = [k for k, _ in events]
    assert kinds[-2:] == ["products", "final"]
    offer = events[-2][1]
    # The cafe's own price and page, never acme-store's product with the same id.
    assert offer == {
        "items": [{"sku": "latte", "name": "Latte", "price": "4.75", "url": f"{CAFE_ORIGIN}/menu"}],
        "checkout_url": "https://www.cafe-shop.example/order",
    }
    assert events[-1][1]["citations"] == [{"n": 1, "title": "Menu", "url": f"{CAFE_ORIGIN}/menu"}]


async def test_suggest_items_is_unavailable_where_not_enabled(harness: Harness) -> None:
    harness.provider.steps = [
        call("suggest_items", query="latte"),
        say("Sorry, I can't help with ordering here."),
        say("CHAT"),
    ]
    token = await harness.token()
    events = parse_sse((await harness.chat(token, "a latte please")).text)
    assert "products" not in [k for k, _ in events]
    tool_result = harness.provider.requests[1][0][-1].content
    assert "not available" in tool_result


async def test_chat_reads_the_cart_the_site_shared(harness: Harness) -> None:
    harness.provider.steps = [call("view_order"), say("You have 2 Lattes [1].")]
    token = await harness.token(CAFE, CAFE_ORIGIN)
    order = {
        "cart": [{"id": "latte", "name": "Latte", "price": 4.75, "qty": 2}],
        "orders": [{"number": "MY-12345", "status": "Preparing", "items": [], "phone": "514"}],
    }
    resp = await harness.chat(token, "What's in my cart?", origin=CAFE_ORIGIN, order=order)
    events = parse_sse(resp.text)
    assert events[-1][0] == "final"
    assert events[-1][1]["citations"][0] == {
        "n": 1,
        "title": "Your order",
        "url": "https://www.cafe-shop.example/order",
    }
    tool_result = harness.provider.requests[1][0][-1].content
    assert '"item_count": 2' in tool_result and "MY-12345" in tool_result
    assert "514" not in tool_result


async def test_view_order_is_unavailable_where_not_enabled(harness: Harness) -> None:
    harness.provider.steps = [call("view_order"), say("Sorry, I can't see it."), say("CHAT")]
    token = await harness.token()
    order = {"cart": [{"id": "latte", "name": "Latte", "price": 4.75, "qty": 2}]}
    await harness.chat(token, "What's in my cart?", order=order)
    assert "not available" in harness.provider.requests[1][0][-1].content
