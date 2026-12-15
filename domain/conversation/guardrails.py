"""Output guardrails applied to the complete answer before the final event.

Tokens stream to the widget as they arrive (for time-to-first-token); the final event
carries the sanitized answer and the widget replaces the streamed text with it. So a
bad link may be visible for the fraction of a second the stream takes, but is never
clickable in the final render, never stored, and never cited.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

from domain.conversation.citations import SourceRegistry
from domain.skills.contract import Citation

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
