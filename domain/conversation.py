"""Turn history, citation numbering and answer guardrails.

Sections:

- citations: Turn-global source numbering for skill results.
- errors: Domain errors: a business rule of the conversation context was broken.
- values: Value objects of the conversation context: immutable, validated on creation.
- events: Domain events raised by the ``Conversation`` aggregate.
- conversation: The ``Conversation`` aggregate root and its ``Message`` entity.
- history: Conversation history as passed between the store and the turn use case.
- context: Domain service: which earlier messages the model sees as conversation context.
- guardrails: Output guardrails applied to the complete answer before the final event.
- repositories: Repository interfaces of the conversation context.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol
from urllib.parse import urlsplit

from domain.skills import CITE_PLACEHOLDER, Citation, SkillResult

# ---- citations ---------------------------------------------------------------------------------
# Literal "[3]"-style markers inside crawled text would be confused with our citations.
_LITERAL_MARKER = re.compile(r"\[(\d{1,3})\]")


class SourceRegistry:
    """Assigns numbers 1..n to sources across all tool calls in one answer."""

    def __init__(self) -> None:
        self._by_number: dict[int, Citation] = {}
        self._by_url: dict[str, int] = {}

    def __len__(self) -> int:
        return len(self._by_number)

    def get(self, number: int) -> Citation | None:
        return self._by_number.get(number)

    def urls(self) -> set[str]:
        return set(self._by_url)

    def _number_for(self, citation: Citation) -> int:
        existing = self._by_url.get(citation.url)
        if existing is not None:
            return existing
        number = len(self._by_number) + 1
        self._by_number[number] = citation
        self._by_url[citation.url] = number
        return number

    def render(self, result: SkillResult) -> str:
        """Replace ``{{cite:i}}`` placeholders with ``[n]`` and register the sources."""
        content = _LITERAL_MARKER.sub(r"(\1)", result.content)
        numbers = [self._number_for(c) for c in result.citations]

        def _sub(match: re.Match[str]) -> str:
            idx = int(match.group(1))
            return f"[{numbers[idx]}]" if 0 <= idx < len(numbers) else ""

        return CITE_PLACEHOLDER.sub(_sub, content)


# ---- errors ------------------------------------------------------------------------------------
class DomainError(Exception):
    """Base class for every rule violation raised by the conversation domain."""


class InvariantViolation(DomainError, ValueError):
    """An entity or value object would be created in an invalid state."""


class InvalidStateTransition(DomainError):
    """A conversation or message cannot move from its current state to the requested one."""


class ConversationArchivedError(DomainError):
    """An archived conversation does not accept new messages."""


class ConversationAccessDenied(DomainError):
    """The conversation belongs to another user."""


class MessageNotRateable(DomainError):
    """Only an assistant reply of the conversation itself can be rated."""


# ---- values ------------------------------------------------------------------------------------
class Role(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class ConversationStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class MessageStatus(StrEnum):
    COMPLETE = "complete"
    FAILED = "failed"  # a user message whose reply could not be produced or stored


@dataclass(frozen=True)
class User:
    """The person chatting: an anonymous widget visitor, scoped to one tenant.

    Its id is minted when the widget opens a session and travels in the session token;
    there are no accounts in Phase 1.
    """

    id: uuid.UUID
    tenant_id: str

    def __post_init__(self) -> None:
        if not self.tenant_id:
            raise InvariantViolation("a user belongs to a tenant")


@dataclass(frozen=True)
class CitationRef:
    """A numbered source shown under an assistant answer."""

    n: int
    title: str
    url: str

    def __post_init__(self) -> None:
        if self.n < 1:
            raise InvariantViolation("citation numbers start at 1")
        if not self.url:
            raise InvariantViolation("a citation needs a url")


@dataclass(frozen=True)
class TokenUsage:
    """Tokens one assistant reply consumed, across all of its model calls."""

    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def __post_init__(self) -> None:
        if self.prompt_tokens < 0 or self.completion_tokens < 0:
            raise InvariantViolation("token counts cannot be negative")


@dataclass(frozen=True)
class ChatbotConfiguration:
    """Conversation limits the chatbot applies to every tenant.

    The tenant-specific part of a chatbot (persona, scope, skills, branding) is its
    ``TenantManifest`` in the tenancy context.
    """

    history_turns: int = 6
    max_message_chars: int = 2000

    def __post_init__(self) -> None:
        if not 0 <= self.history_turns <= 50:
            raise InvariantViolation("history_turns must be between 0 and 50")
        if self.max_message_chars < 1:
            raise InvariantViolation("max_message_chars must be positive")


@dataclass(frozen=True)
class Feedback:
    """A thumbs up (1) or down (-1) on one assistant message."""

    message_id: uuid.UUID
    rating: int
    comment: str | None = None

    def __post_init__(self) -> None:
        if self.rating not in (1, -1):
            raise InvariantViolation("rating must be 1 or -1")
        if self.comment is not None and len(self.comment) > 1000:
            raise InvariantViolation("comment is limited to 1000 characters")


# ---- events ------------------------------------------------------------------------------------
# Events carry ids and state only, never message content, so publishing them (to logs
# today, to a queue later) cannot leak what a visitor typed.


@dataclass(frozen=True)
class DomainEvent:
    tenant_id: str
    conversation_id: uuid.UUID
    occurred_at: datetime

    @property
    def name(self) -> str:
        return type(self).__name__


@dataclass(frozen=True)
class ConversationStarted(DomainEvent):
    user_id: uuid.UUID


@dataclass(frozen=True)
class MessagePosted(DomainEvent):
    message_id: uuid.UUID
    role: Role
    seq: int


@dataclass(frozen=True)
class MessageFailed(DomainEvent):
    message_id: uuid.UUID


@dataclass(frozen=True)
class ConversationArchived(DomainEvent):
    pass


@dataclass(frozen=True)
class ConversationDeleted(DomainEvent):
    pass


# ---- conversation ------------------------------------------------------------------------------
# Business rules enforced here:
#
# - A conversation belongs to exactly one user, in that user's tenant.
# - A message belongs to exactly one conversation, and is created only through it.
# - An archived conversation accepts no new messages.
# - Messages keep their chronological order: each gets the next sequence number and a
#   timestamp no earlier than the previous message's.
# - An assistant reply references its conversation and answers one of its user messages.
# - State transitions are validated: active -> archived only; complete -> failed only,
#   and only for user messages.

_TRANSITIONS: dict[ConversationStatus, frozenset[ConversationStatus]] = {
    ConversationStatus.ACTIVE: frozenset({ConversationStatus.ARCHIVED}),
    ConversationStatus.ARCHIVED: frozenset(),
}


@dataclass(frozen=True)
class Message:
    id: uuid.UUID
    conversation_id: uuid.UUID
    seq: int
    role: Role
    content: str
    created_at: datetime
    status: MessageStatus = MessageStatus.COMPLETE
    citations: tuple[CitationRef, ...] = ()
    grounded: bool | None = None
    model: str | None = None

    def __post_init__(self) -> None:
        if self.seq < 1:
            raise InvariantViolation("message sequence numbers start at 1")
        if self.role is Role.USER and not self.content.strip():
            raise InvariantViolation("a user message cannot be empty")
        if self.role is Role.USER and (self.citations or self.grounded is not None):
            raise InvariantViolation("only assistant messages carry citations")


@dataclass(eq=False)
class Conversation:
    id: uuid.UUID
    tenant_id: str
    user_id: uuid.UUID
    manifest_version: int
    created_at: datetime
    updated_at: datetime
    status: ConversationStatus = ConversationStatus.ACTIVE
    last_seq: int = 0
    _events: list[DomainEvent] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        if not self.tenant_id:
            raise InvariantViolation("a conversation belongs to a tenant")
        if self.last_seq < 0:
            raise InvariantViolation("last_seq cannot be negative")

    # ---- factory ---------------------------------------------------------------------

    @classmethod
    def start(
        cls,
        user: User,
        *,
        manifest_version: int,
        now: datetime,
        conversation_id: uuid.UUID | None = None,
    ) -> Conversation:
        conversation = cls(
            id=conversation_id or uuid.uuid4(),
            tenant_id=user.tenant_id,
            user_id=user.id,
            manifest_version=manifest_version,
            created_at=now,
            updated_at=now,
        )
        conversation._record(ConversationStarted(user.tenant_id, conversation.id, now, user.id))
        return conversation

    # ---- queries -----------------------------------------------------------------------

    @property
    def is_archived(self) -> bool:
        return self.status is ConversationStatus.ARCHIVED

    def is_owned_by(self, user: User) -> bool:
        return self.user_id == user.id and self.tenant_id == user.tenant_id

    def ensure_owned_by(self, user: User) -> None:
        if not self.is_owned_by(user):
            raise ConversationAccessDenied(str(self.id))

    # ---- commands ----------------------------------------------------------------------

    def post_user_message(self, content: str, *, now: datetime) -> Message:
        self._ensure_accepts_messages()
        return self._append(Role.USER, content.strip(), now)

    def add_assistant_reply(
        self,
        reply_to: Message,
        content: str,
        *,
        now: datetime,
        citations: tuple[CitationRef, ...] = (),
        grounded: bool,
        model: str | None,
    ) -> Message:
        self._ensure_accepts_messages()
        self._ensure_contains(reply_to)
        if reply_to.role is not Role.USER:
            raise InvariantViolation("an assistant reply answers a user message")
        if reply_to.status is not MessageStatus.COMPLETE:
            raise InvalidStateTransition("cannot answer a failed message")
        return self._append(
            Role.ASSISTANT, content, now, citations=citations, grounded=grounded, model=model
        )

    def mark_failed(self, message: Message, *, now: datetime) -> Message:
        """The reply to ``message`` could not be produced; keep it, flagged, out of context."""
        self._ensure_contains(message)
        if message.role is not Role.USER:
            raise InvalidStateTransition("only user messages can be marked failed")
        if message.status is not MessageStatus.COMPLETE:
            raise InvalidStateTransition(f"message is already {message.status}")
        self.updated_at = max(self.updated_at, now)
        self._record(MessageFailed(self.tenant_id, self.id, now, message.id))
        return replace(message, status=MessageStatus.FAILED)

    def rate(self, message: Message, rating: int, comment: str | None = None) -> Feedback:
        """Feedback on one of this conversation's assistant replies; nothing else is rateable."""
        if message.conversation_id != self.id or message.role is not Role.ASSISTANT:
            raise MessageNotRateable(str(message.id))
        return Feedback(message_id=message.id, rating=rating, comment=comment)

    def archive(self, *, now: datetime) -> None:
        self._transition(ConversationStatus.ARCHIVED, now)
        self._record(ConversationArchived(self.tenant_id, self.id, now))

    def delete(self, *, now: datetime) -> None:
        """Record the deletion; the repository removes the conversation and its messages."""
        self._record(ConversationDeleted(self.tenant_id, self.id, now))

    def pull_events(self) -> list[DomainEvent]:
        events, self._events = self._events, []
        return events

    # ---- internals ---------------------------------------------------------------------

    def _append(
        self,
        role: Role,
        content: str,
        now: datetime,
        *,
        citations: tuple[CitationRef, ...] = (),
        grounded: bool | None = None,
        model: str | None = None,
    ) -> Message:
        # Never go back in time, even if clocks drift between API workers.
        created_at = max(now, self.updated_at)
        message = Message(
            id=uuid.uuid4(),
            conversation_id=self.id,
            seq=self.last_seq + 1,
            role=role,
            content=content,
            created_at=created_at,
            citations=citations,
            grounded=grounded,
            model=model,
        )
        self.last_seq = message.seq
        self.updated_at = created_at
        self._record(
            MessagePosted(self.tenant_id, self.id, created_at, message.id, role, message.seq)
        )
        return message

    def _ensure_accepts_messages(self) -> None:
        if self.is_archived:
            raise ConversationArchivedError(str(self.id))

    def _ensure_contains(self, message: Message) -> None:
        if message.conversation_id != self.id or not 1 <= message.seq <= self.last_seq:
            raise InvariantViolation("message does not belong to this conversation")

    def _transition(self, target: ConversationStatus, now: datetime) -> None:
        if target not in _TRANSITIONS[self.status]:
            raise InvalidStateTransition(f"conversation cannot go from {self.status} to {target}")
        self.status = target
        self.updated_at = max(self.updated_at, now)

    def _record(self, event: DomainEvent) -> None:
        self._events.append(event)


# ---- history -----------------------------------------------------------------------------------
@dataclass(frozen=True)
class HistoryTurn:
    role: Literal["user", "assistant"]
    content: str


# ---- context -----------------------------------------------------------------------------------
def select_context(messages: Sequence[Message], *, turns: int) -> list[HistoryTurn]:
    """The last ``turns`` exchanges, oldest first.

    Failed messages are left out: they never got an answer, and resending them to the
    model would make it answer an old question instead of the current one.
    """
    if turns <= 0:
        return []
    usable = sorted(
        (m for m in messages if m.status is MessageStatus.COMPLETE), key=lambda m: m.seq
    )[-turns * 2 :]
    return [
        HistoryTurn(role="user" if m.role is Role.USER else "assistant", content=m.content)
        for m in usable
    ]


# ---- guardrails --------------------------------------------------------------------------------
# Tokens stream to the widget as they arrive (for time-to-first-token); the final event
# carries the sanitized answer and the widget replaces the streamed text with it. So a
# bad link may be visible for the fraction of a second the stream takes, but is never
# clickable in the final render, never stored, and never cited.

_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]\n]{1,200})\]\((\S+?)\)")
_BARE_URL_RE = re.compile(r"(?<![(\[])\bhttps?://[^\s<>()\[\]]+")
_CITATION_RE = re.compile(r"\[(\d{1,3})\](?!\()")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


@dataclass(frozen=True)
class GuardrailResult:
    text: str
    citations: list[tuple[int, Citation]]
    removed_citations: list[int] = field(default_factory=list)
    removed_links: list[str] = field(default_factory=list)

    @property
    def grounded(self) -> bool:
        return bool(self.citations)


def _host_allowed(url: str, allowed_hosts: set[str], cited_urls: set[str]) -> bool:
    if url in cited_urls:
        return True
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return False
    host = parts.hostname.lower()
    return any(host == h or host.endswith("." + h) for h in allowed_hosts)


def apply_guardrails(
    answer: str, sources: SourceRegistry, allowed_hosts: set[str]
) -> GuardrailResult:
    removed_links: list[str] = []
    cited_urls = sources.urls()

    # 1. No markdown images (exfiltration via image URLs).
    text = _IMAGE_RE.sub("", answer)

    # 2. Markdown links must point at tenant hosts or cited sources.
    def _md_link(m: re.Match[str]) -> str:
        label, url = m.group(1), m.group(2)
        if _host_allowed(url, allowed_hosts, cited_urls):
            return m.group(0)
        removed_links.append(url)
        return label

    text = _MD_LINK_RE.sub(_md_link, text)

    # 3. Same for bare URLs.
    def _bare(m: re.Match[str]) -> str:
        url = m.group(0).rstrip(".,;:!?'\"")
        trailing = m.group(0)[len(url) :]
        if _host_allowed(url, allowed_hosts, cited_urls):
            return m.group(0)
        removed_links.append(url)
        return "[link removed]" + trailing

    text = _BARE_URL_RE.sub(_bare, text)

    # 4. Citations must reference a source returned by a tool in this turn.
    used: dict[int, Citation] = {}
    removed: list[int] = []

    def _cite(m: re.Match[str]) -> str:
        n = int(m.group(1))
        citation = sources.get(n)
        if citation is None:
            removed.append(n)
            return ""
        used.setdefault(n, citation)
        return m.group(0)

    text = _CITATION_RE.sub(_cite, text)
    text = _MULTI_SPACE_RE.sub(" ", text).strip()
    return GuardrailResult(
        text=text,
        citations=sorted(used.items()),
        removed_citations=removed,
        removed_links=removed_links,
    )


_CODE_RE = re.compile(
    r"```|~~~"
    r"|^\s*(def|function|func|fn)\s+\w+\s*\("
    r"|^\s*(class\s+\w+\s*[:({]|import\s+[\w.]+|from\s+[\w.]+\s+import\b|#include\b)"
    r"|^\s*(const|let|var)\s+\w+\s*="
    r"|^\s*public\s+(static\s+)?\w+"
    r"|<\?php|<script\b|\bSELECT\b.+\bFROM\b|\bconsole\.log\(|\bprint\(",
    re.MULTILINE,
)
# Greetings, "I don't know", refusals and "I can't do that, contact support" fit in this.
UNGROUNDED_MAX_CHARS = 400


def out_of_scope(answer: str, *, has_sources: bool) -> bool:
    """True when an answer is clearly not about the website (strict scope only).

    Site answers are built from tool results, so they have sources. An answer without
    any source must be short small talk or a refusal; anything longer came from the
    model's own knowledge. Code never belongs in a store assistant's answer.
    """
    if _CODE_RE.search(answer):
        return True
    return not has_sources and len(answer) > UNGROUNDED_MAX_CHARS


ScopeVerdict = Literal["store", "chat", "other"]
"""What the visitor's message is about: the store, small talk, or anything else."""

Outcome = Literal["answer", "off_topic", "not_found", "ask_judge"]


@dataclass(frozen=True)
class ScopeDecision:
    """What to send for a strict-scope answer, and the guardrail that decided it (for logs)."""

    outcome: Outcome
    reason: str | None = None


def decide_outcome(
    answer: str,
    *,
    has_sources: bool,
    model_refused: bool,
    verdict: ScopeVerdict | None = None,
) -> ScopeDecision:
    """The strict-scope policy for one finished answer.

    - Code or a long answer without sources is off-topic.
    - With sources, the answer stands unless the model refused by itself (then the fixed
      refusal in the visitor's language is sent).
    - Without sources only the question tells small talk ("hi"), general knowledge
      ("Paris.") and an invented store fact ("Yes, we sell gift cards.") apart: until the
      scope judge's ``verdict`` is known the outcome is ``ask_judge``. ``other`` is
      refused, ``chat`` is kept (unless it is a refusal: refusals of store questions after
      an empty search are common), and ``store`` is not trusted: ``not_found``.
    """
    if out_of_scope(answer, has_sources=has_sources):
        return ScopeDecision("off_topic", "guardrail_off_topic")
    if has_sources:
        return ScopeDecision("off_topic" if model_refused else "answer")
    if verdict is None:
        return ScopeDecision("ask_judge")
    if verdict == "other" or (verdict == "chat" and model_refused):
        return ScopeDecision("off_topic", "guardrail_off_topic_judge")
    if verdict == "store":
        return ScopeDecision("not_found", "guardrail_ungrounded_answer")
    return ScopeDecision("answer")


def strip_citation_markers(text: str) -> str:
    """History sent back to the model must not carry stale source numbers."""
    return _MULTI_SPACE_RE.sub(" ", _CITATION_RE.sub("", text)).strip()


# ---- repositories ------------------------------------------------------------------------------
# Implementations are bound to one tenant by the unit of work that hands them out, so
# no method takes a tenant id; they must still filter by it explicitly (RLS is the
# second line of defence, not the only one).


class ConversationRepository(Protocol):
    async def get(self, conversation_id: uuid.UUID, *, lock: bool = False) -> Conversation | None:
        """``lock`` holds the row until the unit of work ends (serialises writers)."""
        ...

    async def add(self, conversation: Conversation) -> None: ...

    async def save(self, conversation: Conversation) -> None: ...

    async def delete(self, conversation_id: uuid.UUID) -> None: ...

    async def list_for_user(self, user_id: uuid.UUID, *, limit: int) -> list[Conversation]:
        """Most recently updated first."""
        ...


class MessageRepository(Protocol):
    async def add(self, message: Message) -> None: ...

    async def save(self, message: Message) -> None:
        """Persist a status change; content is immutable."""
        ...

    async def get(self, message_id: uuid.UUID) -> Message | None: ...

    async def recent(
        self,
        conversation_id: uuid.UUID,
        *,
        limit: int,
        before_seq: int | None = None,
        status: MessageStatus | None = None,
    ) -> list[Message]:
        """The latest ``limit`` messages before ``before_seq``, oldest first."""
        ...


class FeedbackRepository(Protocol):
    async def upsert(self, feedback: Feedback) -> None: ...
