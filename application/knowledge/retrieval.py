"""Hybrid retrieval use case: embed the query, then search the tenant's chunks."""

from __future__ import annotations

from domain.knowledge.retrieval import ChunkRepository, Embedder, RetrievedChunk


class HybridRetriever:
    """Embeds the query with the platform embedding model, then runs hybrid search.

    Reranking (cross-encoder) slots in here later; Phase 1 uses RRF ordering only.
    """

    def __init__(self, store: ChunkRepository, embedder: Embedder, *, candidates: int = 30) -> None:
        self._store = store
        self._embedder = embedder
        self._candidates = candidates

    async def search(self, tenant_id: str, query: str, *, top_k: int = 5) -> list[RetrievedChunk]:
        query = query.strip()
        if not query:
            return []
        [vector] = await self._embedder.embed([query])
        return await self._store.hybrid_search(
            tenant_id, query, vector, top_k=top_k, candidates=self._candidates
        )
