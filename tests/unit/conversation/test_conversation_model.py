"""Domain rules of the Conversation aggregate, its messages and value objects."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from domain.conversation.context import select_context
from domain.conversation.conversation import Conversation
from domain.conversation.errors import (
    ConversationAccessDenied,
    ConversationArchivedError,
    InvalidStateTransition,
    InvariantViolation,
    MessageNotRateable,
)
from domain.conversation.values import (
    ChatbotConfiguration,
    CitationRef,
    ConversationStatus,
    Feedback,
    MessageStatus,
    Role,
    TokenUsage,
    User,
)

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ALICE = User(uuid.uuid4(), "acme-store")


def start(user: User = ALICE) -> Conversation:
    return Conversation.start(user, manifest_version=1, now=T0)


def test_conversation_belongs_to_its_user_and_tenant() -> None:
    c = start()
    assert c.user_id == ALICE.id and c.tenant_id == "acme-store"
    assert c.is_owned_by(ALICE)
    c.ensure_owned_by(ALICE)
    for other in (User(uuid.uuid4(), "acme-store"), User(ALICE.id, "beta-shop")):
        assert not c.is_owned_by(other)
        with pytest.raises(ConversationAccessDenied):
            c.ensure_owned_by(other)
    assert [e.name for e in c.pull_events()] == ["ConversationStarted"]
    assert c.pull_events() == []


def test_user_requires_a_tenant() -> None:
    with pytest.raises(InvariantViolation):
        User(uuid.uuid4(), "")


def test_messages_belong_to_the_conversation_in_chronological_order() -> None:
    c = start()
    first = c.post_user_message("  Hello  ", now=T0 + timedelta(seconds=5))
    # A clock that went backwards still cannot put a message before the previous one.
    reply = c.add_assistant_reply(first, "Hi", now=T0, grounded=False, model="m")
    assert (first.seq, reply.seq) == (1, 2) and c.last_seq == 2
    assert first.content == "Hello"
    assert reply.created_at >= first.created_at
    assert first.conversation_id == reply.conversation_id == c.id
    assert reply.role is Role.ASSISTANT
    assert [e.name for e in c.pull_events()][1:] == ["MessagePosted", "MessagePosted"]


def test_user_message_cannot_be_empty() -> None:
    with pytest.raises(InvariantViolation):
        start().post_user_message("   ", now=T0)


def test_archived_conversation_accepts_no_messages() -> None:
    c = start()
    question = c.post_user_message("q", now=T0)
    c.archive(now=T0)
    assert c.status is ConversationStatus.ARCHIVED
    with pytest.raises(ConversationArchivedError):
        c.post_user_message("again", now=T0)
    with pytest.raises(ConversationArchivedError):
        c.add_assistant_reply(question, "late", now=T0, grounded=False, model=None)


def test_state_transitions_are_validated() -> None:
    c = start()
    c.archive(now=T0)
    with pytest.raises(InvalidStateTransition):
        c.archive(now=T0)


def test_assistant_reply_must_answer_a_user_message_of_this_conversation() -> None:
    c, other = start(), start()
    q = c.post_user_message("q", now=T0)
    foreign = other.post_user_message("q", now=T0)
    with pytest.raises(InvariantViolation):
        c.add_assistant_reply(foreign, "a", now=T0, grounded=False, model=None)
    answer = c.add_assistant_reply(q, "a", now=T0, grounded=False, model=None)
    with pytest.raises(InvariantViolation):
        c.add_assistant_reply(answer, "a", now=T0, grounded=False, model=None)


def test_only_user_messages_can_fail_and_only_once() -> None:
    c = start()
    q = c.post_user_message("q", now=T0)
    failed = c.mark_failed(q, now=T0)
    assert failed.status is MessageStatus.FAILED and q.status is MessageStatus.COMPLETE
    with pytest.raises(InvalidStateTransition):
        c.mark_failed(failed, now=T0)
    with pytest.raises(InvalidStateTransition):
        c.add_assistant_reply(failed, "a", now=T0, grounded=False, model=None)
    q2 = c.post_user_message("q2", now=T0)
    a2 = c.add_assistant_reply(q2, "a", now=T0, grounded=True, model=None)
    with pytest.raises(InvalidStateTransition):
        c.mark_failed(a2, now=T0)
    assert "MessageFailed" in [e.name for e in c.pull_events()]


def test_context_skips_failed_messages_and_keeps_the_last_turns() -> None:
    c = start()
    messages = []
    for i in range(4):
        q = c.post_user_message(f"q{i}", now=T0)
        messages += [q, c.add_assistant_reply(q, f"a{i}", now=T0, grounded=False, model=None)]
    lost = c.mark_failed(c.post_user_message("lost", now=T0), now=T0)
    context = select_context([*messages, lost], turns=2)
    assert [t.content for t in context] == ["q2", "a2", "q3", "a3"]
    assert [t.role for t in context] == ["user", "assistant", "user", "assistant"]
    assert select_context(messages, turns=0) == []


@pytest.mark.parametrize(
    "build",
    [
        lambda: TokenUsage("m", prompt_tokens=-1),
        lambda: ChatbotConfiguration(history_turns=-1),
        lambda: ChatbotConfiguration(max_message_chars=0),
        lambda: Feedback(uuid.uuid4(), rating=2),
        lambda: Feedback(uuid.uuid4(), rating=1, comment="x" * 1001),
        lambda: CitationRef(0, "t", "https://a.example"),
    ],
)
def test_value_objects_reject_invalid_values(build: object) -> None:
    with pytest.raises(InvariantViolation):
        build()  # type: ignore[operator]


def test_only_assistant_replies_of_this_conversation_can_be_rated() -> None:
    c = start()
    question = c.post_user_message("Returns?", now=T0)
    reply = c.add_assistant_reply(question, "30 days.", now=T0, grounded=True, model="m")
    feedback = c.rate(reply, -1, "too short")
    assert feedback == Feedback(reply.id, rating=-1, comment="too short")
    other = start()
    foreign = other.add_assistant_reply(
        other.post_user_message("hi", now=T0), "hello", now=T0, grounded=False, model="m"
    )
    for message in (question, foreign):
        with pytest.raises(MessageNotRateable):
            c.rate(message, 1)
    with pytest.raises(InvariantViolation):
        c.rate(reply, 5)
