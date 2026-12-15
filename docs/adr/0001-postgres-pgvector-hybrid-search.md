# ADR-0001: Postgres + pgvector with hybrid search and row-level security

Status: accepted (Phase 1) · Date: 2026-11-17

## Context
We need vector search, keyword search, tenants, conversations and feedback, with hard
tenant isolation, for about 20 tenants × 100k chunks in the MVP.

## Decision
- One PostgreSQL 16 database with pgvector. HNSW index on `vector_cosine_ops`.
- Hybrid retrieval in one SQL statement: top-30 by cosine distance plus top-30 by
  `ts_rank_cd` full-text, fused with Reciprocal Rank Fusion (k=60), top-5 returned.
- Keyword side uses the `simple` text-search config (no stemming) so EN and FR behave the
  same, and turns the query into an OR query so natural questions still match.
- Every tenant table has `tenant_id`, `ENABLE` + `FORCE ROW LEVEL SECURITY`, and a policy on
  `current_setting('app.tenant_id')`. The app sets it per transaction (`set_config(..., true)`)
  and connects as a non-superuser role. Every query *also* filters `tenant_id` explicitly.
- The embedding model name is stored on every chunk so we can re-embed later.

## Consequences
- Six moving parts instead of eight; one backup story.
- `simple` config loses stemming ("returns" ≠ "return"). The vector side covers most of
  this; revisit with per-language configs if the golden set shows keyword misses.
- The vector column dimension is fixed by the embedding model (bge-m3 = 1024). Switching to
  a model with a different dimension needs a migration and a re-embed.
- An HNSW index over all tenants plus a `tenant_id` filter can return fewer than k rows
  for small tenants when the index is large. Fine at MVP scale; at >10M vectors consider
  per-tenant partial indexes, partitioning, or a dedicated vector DB (Qdrant).
- No reranker yet. A cross-encoder on the 30 candidates is the first Phase 2 quality lever.
