"""Heading-aware chunker.

Input is a cleaned document split into sections (heading path + text). Output chunks
are ~``target_tokens`` long (never above ``max_tokens``), break preferentially at
section boundaries, and carry ~``overlap_ratio`` of trailing text into the next chunk
when a long section has to be split.

Token counts are estimated (``words * 1.3``) rather than computed with the embedding
model's tokenizer: it is model-agnostic and accurate enough for sizing chunks.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý0-9\"'«(])")
_WS_RE = re.compile(r"[ \t]+")


def estimate_tokens(text: str) -> int:
    return int(len(text.split()) * 1.3) + 1


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Section:
    heading_path: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class Chunk:
    index: int
    section_path: str
    text: str
    token_estimate: int
    content_hash: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "content_hash", content_hash(f"{self.section_path}\n{self.text}"))


def _split_units(text: str, max_tokens: int) -> list[str]:
    """Paragraphs, falling back to sentences, then to word windows, so no unit > max."""
    units: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = _WS_RE.sub(" ", para).strip()
        if not para:
            continue
        if estimate_tokens(para) <= max_tokens:
            units.append(para)
            continue
        for sentence in _SENTENCE_RE.split(para):
            if estimate_tokens(sentence) <= max_tokens:
                units.append(sentence)
                continue
            words = sentence.split()
            step = max(1, int(max_tokens / 1.3) - 1)
            units.extend(" ".join(words[i : i + step]) for i in range(0, len(words), step))
    return units


def _tail_overlap(units: list[str], overlap_tokens: int) -> list[str]:
    """Whole trailing units that fit the budget; if none fits, the last unit's tail words."""
    if overlap_tokens <= 0 or not units:
        return []
    tail: list[str] = []
    total = 0
    for unit in reversed(units):
        cost = estimate_tokens(unit)
        if total + cost > overlap_tokens:
            break
        tail.insert(0, unit)
        total += cost
    if not tail:
        n_words = max(1, int(overlap_tokens / 1.3))
        tail = [" ".join(units[-1].split()[-n_words:])]
    return tail


def chunk_sections(
    sections: list[Section],
    *,
    target_tokens: int = 500,
    max_tokens: int = 800,
    min_tokens: int = 120,
    overlap_ratio: float = 0.12,
) -> list[Chunk]:
    if not 0 < min_tokens <= target_tokens <= max_tokens:
        raise ValueError("require 0 < min_tokens <= target_tokens <= max_tokens")
    if not 0 <= overlap_ratio < 0.5:
        raise ValueError("overlap_ratio must be in [0, 0.5)")
    overlap_tokens = int(target_tokens * overlap_ratio)

    chunks: list[Chunk] = []
    buf: list[str] = []
    buf_tokens = 0
    buf_path = ""

    def flush() -> None:
        nonlocal buf, buf_tokens
        text = "\n\n".join(buf).strip()
        if text:
            chunks.append(Chunk(len(chunks), buf_path, text, estimate_tokens(text)))
        buf, buf_tokens = [], 0

    for section in sections:
        path = " > ".join(h for h in section.heading_path if h)
        units = _split_units(section.text, max_tokens)
        if not units:
            continue
        # New section: close the current chunk if it is already big enough.
        if buf and buf_tokens >= min_tokens:
            flush()
        if not buf:
            buf_path = path
        heading = section.heading_path[-1] if section.heading_path else ""
        if heading and buf and buf_path != path:
            units = [f"{heading}:", *units] if len(heading) < 120 else units
        for unit in units:
            cost = estimate_tokens(unit)
            if buf and buf_tokens + cost > target_tokens and buf_tokens >= min_tokens:
                carried = _tail_overlap(buf, overlap_tokens)
                flush()
                buf_path = path
                buf = list(carried)
                buf_tokens = sum(estimate_tokens(u) for u in buf)
            if buf_tokens + cost > max_tokens and buf:
                flush()
                buf_path = path
            buf.append(unit)
            buf_tokens += cost
    flush()
    return chunks
