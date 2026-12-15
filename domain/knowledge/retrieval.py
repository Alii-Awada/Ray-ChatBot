"""Retrieval model and the ports the knowledge context depends on.

The application layer talks to storage and embeddings only through these protocols;
the pgvector store and the Ollama embedder are adapters that satisfy them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from domain.knowledge.chunking import Chunk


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
