"""Retrieval eval: Recall@k and MRR over a golden question set.

Golden file format (YAML list):
  - question: "How long do I have to return an item?"
    expected_urls: ["https://www.acme.com/help/returns"]
  - question: "Do you sell cars?"
    expected_urls: []        # should-refuse question: excluded from recall/MRR

Usage:
  uv run python evals/retrieval.py --tenant demo-store --golden evals/golden/demo-store.yaml \
      --min-recall 0.85
Exit code 1 when the gate fails, so CI can block a release.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from domain.knowledge.retrieval import Retriever


@dataclass(frozen=True)
class GoldenItem:
    question: str
    expected_urls: list[str]


@dataclass
class RetrievalReport:
    questions: int
    answerable: int
    recall_at_k: float
    mrr: float
    k: int
    misses: list[str]


def load_golden(path: Path) -> list[GoldenItem]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    return [
        GoldenItem(str(r["question"]), [str(u) for u in r.get("expected_urls") or []]) for r in raw
    ]


async def evaluate(
    retriever: Retriever, tenant_id: str, items: list[GoldenItem], k: int = 5
) -> RetrievalReport:
    hits = 0
    rr_total = 0.0
    misses: list[str] = []
    answerable = [i for i in items if i.expected_urls]
    for item in answerable:
        results = await retriever.search(tenant_id, item.question, top_k=k)
        urls = [r.url for r in results]
        rank = next((pos for pos, u in enumerate(urls, 1) if u in item.expected_urls), None)
        if rank is None:
            misses.append(item.question)
        else:
            hits += 1
            rr_total += 1.0 / rank
    n = len(answerable) or 1
    return RetrievalReport(len(items), len(answerable), hits / n, rr_total / n, k, misses)


async def _main(args: argparse.Namespace) -> int:
    from application.knowledge.retrieval import HybridRetriever
    from infrastructure.knowledge.pg_chunk_store import ChunkStore
    from infrastructure.llm.ollama import OllamaClient, OllamaEmbedder
    from infrastructure.shared.database import Database

    db = Database(os.environ["DATABASE_URL"])
    await db.connect()
    ollama = OllamaClient(os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"))
    try:
        embedder = OllamaEmbedder(ollama, os.environ.get("OLLAMA_EMBED_MODEL", "bge-m3"))
        report = await evaluate(
            HybridRetriever(ChunkStore(db), embedder), args.tenant, load_golden(args.golden), args.k
        )
    finally:
        await ollama.aclose()
        await db.close()
    print(json.dumps(asdict(report), indent=2, ensure_ascii=False))
    return 0 if report.recall_at_k >= args.min_recall else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--golden", type=Path, required=True)
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--min-recall", type=float, default=0.85)
    sys.exit(asyncio.run(_main(parser.parse_args())))
