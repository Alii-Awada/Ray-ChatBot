"""Documents, chunks, and the retrieval/storage ports.

Sections:

- chunking: Heading-aware chunker.
- documents: Site documents as the knowledge context sees them, and the ports that produce them.
- retrieval: Retrieval model and the ports the knowledge context depends on.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID

from domain.tenancy import SiteSource

# ---- chunking ----------------------------------------------------------------------------------
# Input is a cleaned document split into sections (heading path + text). Output chunks
# are ~``target_tokens`` long (never above ``max_tokens``), break preferentially at
# section boundaries, and carry ~``overlap_ratio`` of trailing text into the next chunk
# when a long section has to be split.
#
# Token counts are estimated (``words * 1.3``) rather than computed with the embedding
# model's tokenizer: it is model-agnostic and accurate enough for sizing chunks.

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


# ---- documents ---------------------------------------------------------------------------------
def on_allowed_host(url: str, allowed_hosts: set[str]) -> bool:
    """Whether ``url`` is an http(s) page on one of the tenant's hosts (exact host match).

    Only such pages may be crawled or indexed: content from any other host would be stored,
    searched and cited as the tenant's own.
    """
    parts = urlsplit(url)
    return parts.scheme in {"http", "https"} and (parts.hostname or "").lower() in allowed_hosts


@dataclass(frozen=True)
class FetchedPage:
    url: str
    html: str


@dataclass(frozen=True)
class CleanDocument:
    url: str
    title: str
    language: str
    sections: list[Section]

    @property
    def text(self) -> str:
        return "\n\n".join(s.text for s in self.sections)


class PageSource(Protocol):
    """Discovers a tenant's public URLs and fetches them (robots-aware)."""

    async def discover(self, source: SiteSource, allowed_hosts: set[str]) -> list[str]: ...

    async def fetch(self, url: str) -> FetchedPage | None: ...


class HtmlCleaner(Protocol):
    """Turns raw HTML into a heading-structured document."""

    def __call__(self, html: str, url: str, default_language: str = "en") -> CleanDocument: ...


class PageObserver(Protocol):
    """Told about every page the pipeline indexed, with its raw HTML (e.g. to read products).

    ``url`` is the stored document URL (the canonical one when it is on the tenant's hosts).
    """

    async def page_indexed(self, tenant_id: str, url: str, html: str) -> None: ...


# ---- retrieval ---------------------------------------------------------------------------------
# The application layer talks to storage and embeddings only through these protocols;
# the pgvector store and the Ollama embedder are adapters that satisfy them.


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: UUID
    url: str
    title: str
    section_path: str
    content: str
    similarity: float  # cosine similarity of the vector match (0 if keyword-only)
    score: float  # fused RRF score used for ordering


class Retriever(Protocol):
    async def search(
        self, tenant_id: str, query: str, *, top_k: int = 5
    ) -> list[RetrievedChunk]: ...


class Embedder(Protocol):
    model: str

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class ChunkRepository(Protocol):
    """Tenant-scoped chunk persistence and hybrid search."""

    async def existing_hashes(self, tenant_id: str, url: str) -> dict[int, str]: ...

    async def upsert_document(
        self,
        tenant_id: str,
        *,
        url: str,
        title: str,
        language: str,
        doc_hash: str,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Sequence[float] | None],
        embedding_model: str,
    ) -> int: ...

    async def delete_documents_not_in(self, tenant_id: str, keep_urls: Sequence[str]) -> int: ...

    async def hybrid_search(
        self,
        tenant_id: str,
        query: str,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        candidates: int = 30,
    ) -> list[RetrievedChunk]: ...
