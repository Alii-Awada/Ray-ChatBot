"""pgvector chunk store: implements ChunkRepository (cosine + full-text, fused with RRF)."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

import numpy as np

from domain.knowledge.chunking import Chunk
from domain.knowledge.retrieval import RetrievedChunk
from infrastructure.shared.database import Database

RRF_K = 60


# Keyword side: plainto_tsquery gives an AND query; we turn it into OR so natural
# questions still match, and let ts_rank_cd reward chunks matching more terms.
_HYBRID_SQL = """
WITH q AS (
    SELECT NULLIF(replace(plainto_tsquery('simple', $3)::text, '&', '|'), '')::tsquery AS tsq
),
vec AS (
    SELECT c.id, 1 - (c.embedding <=> $1) AS sim,
           row_number() OVER (ORDER BY c.embedding <=> $1) AS rnk
    FROM chunks c
    WHERE c.tenant_id = $2
    ORDER BY c.embedding <=> $1
    LIMIT $4
),
kw AS (
    SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, q.tsq) DESC) AS rnk
    FROM chunks c, q
    WHERE c.tenant_id = $2 AND q.tsq IS NOT NULL AND c.tsv @@ q.tsq
    ORDER BY ts_rank_cd(c.tsv, q.tsq) DESC
    LIMIT $4
),
ids AS (SELECT id FROM vec UNION SELECT id FROM kw)
SELECT c.id, c.url, c.title, c.section_path, c.content,
       COALESCE(vec.sim, 0)::float8 AS sim,
       (COALESCE(1.0 / ($6 + vec.rnk), 0) + COALESCE(1.0 / ($6 + kw.rnk), 0))::float8 AS score
FROM ids
JOIN chunks c ON c.id = ids.id
LEFT JOIN vec ON vec.id = ids.id
LEFT JOIN kw ON kw.id = ids.id
WHERE c.tenant_id = $2
ORDER BY score DESC
LIMIT $5
"""


class ChunkStore:
    """Tenant-scoped reads and writes.

    Isolation is enforced twice: RLS via ``Database.tenant_tx`` and an explicit
    ``tenant_id = $n`` predicate on every query.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    async def existing_hashes(self, tenant_id: str, url: str) -> dict[int, str]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT chunk_index, content_hash FROM chunks WHERE tenant_id = $1 AND url = $2",
                tenant_id,
                url,
            )
        return {r["chunk_index"]: r["content_hash"] for r in rows}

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
    ) -> int:
        """Replace a document's chunks; ``None`` embeddings mean "unchanged, keep".

        Returns the number of chunks written.
        """
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings length mismatch")
        async with self._db.tenant_tx(tenant_id) as conn:
            doc_id: UUID = await conn.fetchval(
                """
                INSERT INTO documents (tenant_id, url, title, language, content_hash)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (tenant_id, url) DO UPDATE
                   SET title = EXCLUDED.title, language = EXCLUDED.language,
                       content_hash = EXCLUDED.content_hash, fetched_at = now()
                RETURNING id
                """,
                tenant_id,
                url,
                title,
                language,
                doc_hash,
            )
            await conn.execute(
                "DELETE FROM chunks"
                " WHERE tenant_id = $1 AND document_id = $2 AND chunk_index >= $3",
                tenant_id,
                doc_id,
                len(chunks),
            )
            rows = [
                (
                    tenant_id,
                    doc_id,
                    chunk.index,
                    url,
                    title,
                    chunk.section_path,
                    language,
                    chunk.text,
                    chunk.content_hash,
                    np.asarray(vector, dtype=np.float32),
                    embedding_model,
                )
                for chunk, vector in zip(chunks, embeddings, strict=True)
                if vector is not None
            ]
            if rows:  # one round trip for the whole document, same transaction
                await conn.executemany(
                    """
                    INSERT INTO chunks (tenant_id, document_id, chunk_index, url, title,
                                        section_path, language, content, content_hash,
                                        embedding, embedding_model)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                    ON CONFLICT (tenant_id, document_id, chunk_index) DO UPDATE
                       SET url = EXCLUDED.url, title = EXCLUDED.title,
                           section_path = EXCLUDED.section_path, language = EXCLUDED.language,
                           content = EXCLUDED.content, content_hash = EXCLUDED.content_hash,
                           embedding = EXCLUDED.embedding,
                           embedding_model = EXCLUDED.embedding_model
                    """,
                    rows,
                )
            written = len(rows)
        return written

    async def delete_documents_not_in(self, tenant_id: str, keep_urls: Sequence[str]) -> int:
        async with self._db.tenant_tx(tenant_id) as conn:
            result: str = await conn.execute(
                "DELETE FROM documents WHERE tenant_id = $1 AND NOT (url = ANY($2::text[]))",
                tenant_id,
                list(keep_urls),
            )
        return int(result.split()[-1])

    async def hybrid_search(
        self,
        tenant_id: str,
        query: str,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        candidates: int = 30,
    ) -> list[RetrievedChunk]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                _HYBRID_SQL,
                np.asarray(query_embedding, dtype=np.float32),
                tenant_id,
                query,
                candidates,
                top_k,
                RRF_K,
            )
        return [
            RetrievedChunk(
                chunk_id=r["id"],
                url=r["url"],
                title=r["title"],
                section_path=r["section_path"],
                content=r["content"],
                similarity=float(r["sim"]),
                score=float(r["score"]),
            )
            for r in rows
        ]
