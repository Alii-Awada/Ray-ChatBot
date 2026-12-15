"""Integration tests against real Postgres + pgvector, including tenant isolation."""

from __future__ import annotations

from typing import Any

import asyncpg
import pytest

from application.knowledge.retrieval import HybridRetriever
from domain.knowledge.chunking import Section, chunk_sections
from infrastructure.knowledge.pg_chunk_store import ChunkStore

pytestmark = pytest.mark.db


async def index(
    store: ChunkStore, embedder: Any, tenant: str, url: str, title: str, text: str
) -> None:
    chunks = chunk_sections([Section((title,), text)])
    vectors = await embedder.embed([f"{title}\n\n{c.text}" for c in chunks])
    await store.upsert_document(
        tenant,
        url=url,
        title=title,
        language="en",
        doc_hash=url,
        chunks=chunks,
        embeddings=vectors,
        embedding_model=embedder.model,
    )


async def seed(store: ChunkStore, embedder: Any) -> None:
    await index(
        store,
        embedder,
        "tenant-a",
        "https://a.example/returns",
        "Returns policy",
        "You can return any unworn item within 30 days for a full refund.",
    )
    await index(
        store,
        embedder,
        "tenant-a",
        "https://a.example/shipping",
        "Shipping",
        "Standard shipping takes 3 to 5 business days across Canada.",
    )
    await index(
        store,
        embedder,
        "tenant-b",
        "https://b.example/returns",
        "Returns policy",
        "SECRET-B: returns accepted within 14 days, store credit only.",
    )


async def test_hybrid_search_finds_relevant_chunk(db: Any, embedder: Any) -> None:
    store = ChunkStore(db)
    await seed(store, embedder)
    hits = await HybridRetriever(store, embedder).search(
        "tenant-a", "how many days to return an item"
    )
    assert hits[0].url == "https://a.example/returns"
    assert hits[0].similarity > 0.2


async def test_search_never_crosses_tenants(db: Any, embedder: Any) -> None:
    store = ChunkStore(db)
    await seed(store, embedder)
    retriever = HybridRetriever(store, embedder)
    for query in ["returns policy", "SECRET-B store credit", "14 days", "refund"]:
        hits = await retriever.search("tenant-a", query, top_k=20)
        assert all(h.url.startswith("https://a.example") for h in hits), query
        assert not any("SECRET-B" in h.content for h in hits)
    assert await retriever.search("tenant-c", "returns") == []


async def test_rls_blocks_unscoped_and_cross_tenant_access(
    db: Any, app_dsn: str, embedder: Any
) -> None:
    store = ChunkStore(db)
    await seed(store, embedder)
    conn = await asyncpg.connect(app_dsn)
    try:
        is_super = await conn.fetchval("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        if is_super:
            pytest.skip("RLS check needs TEST_APP_DATABASE_URL with a non-superuser role")
        # No tenant set: RLS hides everything, even with no WHERE clause.
        assert await conn.fetchval("SELECT count(*) FROM chunks") == 0
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', 'tenant-a', true)")
            # Even a query that *asks* for tenant-b returns nothing.
            assert (
                await conn.fetchval("SELECT count(*) FROM chunks WHERE tenant_id = 'tenant-b'") == 0
            )
            assert await conn.fetchval("SELECT count(*) FROM chunks") == 2
            # Writes into another tenant are rejected by WITH CHECK.
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute(
                    "INSERT INTO conversations (id, tenant_id, user_id, manifest_version) "
                    "VALUES (gen_random_uuid(), 'tenant-b', gen_random_uuid(), 1)"
                )
    finally:
        await conn.close()


async def test_upsert_skips_unchanged_and_trims_removed_chunks(db: Any, embedder: Any) -> None:
    store = ChunkStore(db)
    long_text = "\n\n".join(" ".join(f"w{p}x{i}" for i in range(80)) for p in range(12))
    chunks = chunk_sections([Section(("Doc",), long_text)], target_tokens=200, max_tokens=300)
    assert len(chunks) >= 3
    vecs = await embedder.embed([c.text for c in chunks])
    kw = dict(
        url="https://a.example/doc", title="Doc", language="en", doc_hash="h", embedding_model="m"
    )
    assert await store.upsert_document("tenant-a", chunks=chunks, embeddings=vecs, **kw) == len(
        chunks
    )
    hashes = await store.existing_hashes("tenant-a", "https://a.example/doc")
    assert hashes == {c.index: c.content_hash for c in chunks}
    # Same content: nothing re-embedded (None) and nothing written.
    assert (
        await store.upsert_document(
            "tenant-a", chunks=chunks, embeddings=[None] * len(chunks), **kw
        )
        == 0
    )
    # Document shrank: trailing chunks are removed.
    await store.upsert_document("tenant-a", chunks=chunks[:1], embeddings=[None], **kw)
    assert len(await store.existing_hashes("tenant-a", "https://a.example/doc")) == 1


async def test_prune_documents(db: Any, embedder: Any) -> None:
    store = ChunkStore(db)
    await seed(store, embedder)
    deleted = await store.delete_documents_not_in("tenant-a", ["https://a.example/returns"])
    assert deleted == 1
    # tenant-b untouched
    assert await store.existing_hashes("tenant-b", "https://b.example/returns")
