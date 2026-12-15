"""Application use cases against in-memory adapters (no database, no model)."""

from __future__ import annotations

import uuid

import pytest

from application.conversation.commands import (
    ArchiveConversation,
    CreateConversation,
    DeleteConversation,
    SubmitFeedback,
)
from application.conversation.errors import (
    ConversationArchived,
    ConversationNotFound,
    InvalidState,
    MessageNotFound,
    MessageTooLong,
    RuleViolated,
    ValidationFailed,
)
from application.conversation.ports import ConversationDeps, TurnEvent
from application.conversation.queries import (
    GetConversation,
    GetConversationHistory,
    ListConversations,
)
from application.conversation.send_message import (
    ProductItem,
    ProductSuggestions,
    ReplyCompleted,
    ReplyDelta,
    ReplyFailed,
    SendMessage,
    SendMessageEvent,
    ToolActivity,
)
from domain.conversation.guardrails import GuardrailResult
from domain.conversation.values import MessageStatus, Role, TokenUsage, User
from domain.llm.types import ProviderUnavailableError
from domain.skills.contract import Citation, ProductOffer
from tests.support.factories import make_manifest
from tests.support.memory import (
    FakeCompletion,
    FakeEvents,
    FakeTokenUsage,
    MemoryDB,
    StaticUser,
    make_deps,
)

A = make_manifest("acme-store")
ALICE = StaticUser(User(uuid.uuid4(), "acme-store"))
BOB = StaticUser(User(uuid.uuid4(), "acme-store"))
EVE = StaticUser(User(ALICE.user.id, "beta-shop"))  # same id, other tenant


def answer(text: str = "Within 30 days [1].") -> list[TurnEvent]:
    return [
        TurnEvent(kind="tool", tool="site_search"),
        TurnEvent(kind="token", text=text),
        TurnEvent(
            kind="final",
            result=GuardrailResult(
                text=text, citations=[(1, Citation(title="Returns", url="https://a.example/r"))]
            ),
            usage=TokenUsage(model="qwen3", prompt_tokens=120, completion_tokens=8),
        ),
    ]


async def run(
    deps: ConversationDeps, user: StaticUser, cid: uuid.UUID, text: str
) -> list[SendMessageEvent]:
    pending = await SendMessage(deps, user).execute(cid, text)
    return [e async for e in pending.events()]


async def new_conversation(deps: ConversationDeps, user: StaticUser = ALICE) -> uuid.UUID:
    return (await CreateConversation(deps, user).execute()).id


async def test_send_message_stores_both_messages_records_usage_and_streams() -> None:
    db, usage, events = MemoryDB(), FakeTokenUsage(), FakeEvents()
    completion = FakeCompletion(*answer())
    deps = make_deps(db, completion, A, token_usage=usage, events=events)
    cid = await new_conversation(deps)

    out = await run(deps, ALICE, cid, "  How long for returns?  ")

    assert [type(e) for e in out] == [ToolActivity, ReplyDelta, ReplyCompleted]
    done = out[-1]
    assert isinstance(done, ReplyCompleted)
    assert done.message.role is Role.ASSISTANT and done.message.seq == 2
    assert done.message.conversation_id == cid and done.message.grounded is True
    assert done.usage.prompt_tokens + done.usage.completion_tokens == 128
    history = await GetConversationHistory(deps, ALICE).execute(cid)
    assert [(m.seq, m.role, m.status) for m in history] == [
        (1, Role.USER, MessageStatus.COMPLETE),
        (2, Role.ASSISTANT, MessageStatus.COMPLETE),
    ]
    assert history[0].content == "How long for returns?"
    assert history[1].citations[0].url == "https://a.example/r"
    assert [(r[1], r[2], r[3].model) for r in usage.records] == [(cid, done.message.id, "qwen3")]
    assert events.names() == ["ConversationStarted", "MessagePosted", "MessagePosted"]
    assert (await GetConversation(deps, ALICE).execute(cid)).message_count == 2


async def test_context_is_the_previous_turns_without_the_new_message() -> None:
    db = MemoryDB()
    completion = FakeCompletion(*answer("first [1]"))
    deps = make_deps(db, completion, A)
    cid = await new_conversation(deps)
    await run(deps, ALICE, cid, "one")
    await run(deps, ALICE, cid, "two")
    history, message = completion.calls[-1]
    assert message == "two"
    assert [(h.role, h.content) for h in history] == [("user", "one"), ("assistant", "first [1]")]


async def test_llm_failure_after_the_user_message_was_stored_marks_it_failed() -> None:
    db, usage = MemoryDB(), FakeTokenUsage()
    completion = FakeCompletion(
        TurnEvent(kind="token", text="par"), ProviderUnavailableError("down")
    )
    deps = make_deps(db, completion, A, token_usage=usage)
    cid = await new_conversation(deps)

    out = await run(deps, ALICE, cid, "hello?")

    assert isinstance(out[-1], ReplyFailed) and out[-1].reason == "unavailable"
    history = await GetConversationHistory(deps, ALICE).execute(cid)
    assert [(m.role, m.status) for m in history] == [(Role.USER, MessageStatus.FAILED)]
    assert out[-1].user_message_id == history[0].id
    assert usage.records == []
    # The failed message is kept for the record but never sent to the model again.
    completion.script = answer()
    await run(deps, ALICE, cid, "retry")
    assert completion.calls[-1][0] == []


async def test_failure_to_store_the_reply_is_compensated() -> None:
    db = MemoryDB()
    deps = make_deps(db, FakeCompletion(*answer()), A)
    cid = await new_conversation(deps)
    pending = await SendMessage(deps, ALICE).execute(cid, "hi")
    db.fail_next_commit = True  # the assistant message's transaction fails
    out = [e async for e in pending.events()]
    assert isinstance(out[-1], ReplyFailed) and out[-1].reason == "internal"
    history = await GetConversationHistory(deps, ALICE).execute(cid)
    assert [(m.role, m.status) for m in history] == [(Role.USER, MessageStatus.FAILED)]


async def test_client_disconnect_mid_stream_marks_the_message_failed() -> None:
    db = MemoryDB()
    deps = make_deps(db, FakeCompletion(*answer()), A)
    cid = await new_conversation(deps)
    pending = await SendMessage(deps, ALICE).execute(cid, "hi")
    stream = pending.events()
    assert isinstance(await anext(stream), ToolActivity)
    await stream.aclose()  # what Starlette does when the client goes away
    history = await GetConversationHistory(deps, ALICE).execute(cid)
    assert [(m.role, m.status) for m in history] == [(Role.USER, MessageStatus.FAILED)]


async def test_token_usage_failure_never_loses_the_answer() -> None:
    deps = make_deps(
        MemoryDB(), FakeCompletion(*answer()), A, token_usage=FakeTokenUsage(fail=True)
    )
    cid = await new_conversation(deps)
    out = await run(deps, ALICE, cid, "hi")
    assert isinstance(out[-1], ReplyCompleted)


async def test_request_validation() -> None:
    deps = make_deps(MemoryDB(), FakeCompletion(*answer()), A)
    cid = await new_conversation(deps)
    with pytest.raises(ValidationFailed):
        await SendMessage(deps, ALICE).execute(cid, "   ")
    with pytest.raises(MessageTooLong):
        await SendMessage(deps, ALICE).execute(cid, "x" * 201)


async def test_ownership_is_enforced_on_every_use_case() -> None:
    db = MemoryDB()
    deps = make_deps(db, FakeCompletion(*answer()), A, make_manifest("beta-shop"))
    cid = await new_conversation(deps)
    await run(deps, ALICE, cid, "hi")
    reply_id = (await GetConversationHistory(deps, ALICE).execute(cid))[1].id
    # Another visitor's conversation is indistinguishable from a missing one.
    error = ConversationNotFound
    for intruder in (BOB, EVE):
        with pytest.raises(error):
            await GetConversation(deps, intruder).execute(cid)
        with pytest.raises(error):
            await GetConversationHistory(deps, intruder).execute(cid)
        with pytest.raises(error):
            await SendMessage(deps, intruder).execute(cid, "hi")
        with pytest.raises(error):
            await ArchiveConversation(deps, intruder).execute(cid)
        with pytest.raises(error):
            await DeleteConversation(deps, intruder).execute(cid)
        with pytest.raises(error):
            await SubmitFeedback(deps, intruder).execute(cid, reply_id, 1, None)
        assert await ListConversations(deps, intruder).execute() == []
    assert len(db.conversations) == 1 and len(db.messages) == 2


async def test_archived_conversation_rejects_messages_and_second_archive() -> None:
    db = MemoryDB()
    deps = make_deps(db, FakeCompletion(*answer()), A)
    cid = await new_conversation(deps)
    view = await ArchiveConversation(deps, ALICE).execute(cid)
    assert view.status == "archived"
    with pytest.raises(ConversationArchived):
        await SendMessage(deps, ALICE).execute(cid, "hi")
    with pytest.raises(InvalidState):
        await ArchiveConversation(deps, ALICE).execute(cid)
    assert db.messages == {}


async def test_list_and_delete() -> None:
    deps = make_deps(MemoryDB(), FakeCompletion(*answer()), A)
    first, second = await new_conversation(deps), await new_conversation(deps)
    await new_conversation(deps, BOB)
    assert {v.id for v in await ListConversations(deps, ALICE).execute()} == {first, second}
    await DeleteConversation(deps, ALICE).execute(first)
    with pytest.raises(ConversationNotFound):
        await GetConversation(deps, ALICE).execute(first)
    assert [v.id for v in await ListConversations(deps, ALICE).execute()] == [second]


async def test_feedback_only_on_own_assistant_messages() -> None:
    db = MemoryDB()
    deps = make_deps(db, FakeCompletion(*answer()), A)
    cid = await new_conversation(deps)
    await run(deps, ALICE, cid, "hi")
    question, reply = await GetConversationHistory(deps, ALICE).execute(cid)
    feedback = SubmitFeedback(deps, ALICE)
    await feedback.execute(cid, reply.id, -1, "too short")
    assert db.feedback[reply.id].rating == -1
    with pytest.raises(MessageNotFound):
        await feedback.execute(cid, question.id, 1, None)
    with pytest.raises(MessageNotFound):
        await feedback.execute(cid, uuid.uuid4(), 1, None)
    with pytest.raises(RuleViolated):
        await feedback.execute(cid, reply.id, 5, None)


async def test_control_characters_are_removed_by_the_use_case_itself() -> None:
    completion = FakeCompletion(*answer())
    deps = make_deps(MemoryDB(), completion, A)
    cid = await new_conversation(deps)
    await run(deps, ALICE, cid, "\x00Re\x1bturns?​\n\tplease ")
    assert completion.calls[-1][1] == "Returns?\n\tplease"
    with pytest.raises(ValidationFailed):
        await SendMessage(deps, ALICE).execute(cid, "\x00\x07 \x1b")


async def test_product_offers_reach_the_delivery_layer_with_the_checkout_page() -> None:
    shop = make_manifest(
        "acme-store",
        skills={
            "suggest_items": {
                "enabled": True,
                "checkout_url": "https://www.acme-store.example/order",
            }
        },
    )
    offer = ProductOffer(sku="latte", name="Latte", price="4.75", url="https://a.example/menu")
    steps = answer("A latte is $4.75 [1].")
    steps.insert(-1, TurnEvent(kind="products", products=(offer,)))
    deps = make_deps(MemoryDB(), FakeCompletion(*steps), shop)
    cid = await new_conversation(deps)

    out = await run(deps, ALICE, cid, "a latte please")

    assert [type(e) for e in out] == [ToolActivity, ReplyDelta, ProductSuggestions, ReplyCompleted]
    suggestions = out[2]
    assert isinstance(suggestions, ProductSuggestions)
    assert suggestions.items == (ProductItem("latte", "Latte", "4.75", "https://a.example/menu"),)
    assert suggestions.checkout_url == "https://www.acme-store.example/order"


async def test_the_shared_cart_reaches_the_completion_and_a_broken_one_is_dropped() -> None:
    completion = FakeCompletion(*answer())
    deps = make_deps(MemoryDB(), completion, A)
    cid = await new_conversation(deps)
    cart = {"cart": [{"id": "latte", "name": "Latte", "price": 4.75, "qty": 2}], "orders": []}

    for order in (cart, {"cart": "not a list"}, None):
        pending = await SendMessage(deps, ALICE).execute(cid, "What's in my cart?", order=order)
        assert [type(e) for e in [e async for e in pending.events()]][-1] is ReplyCompleted

    first, broken, absent = completion.orders
    assert first is not None and [(line.id, line.qty) for line in first.cart] == [("latte", 2)]
    assert broken is None and absent is None  # a malformed snapshot never fails the message
