from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path

from domain.knowledge.retrieval import RetrievedChunk

_spec = importlib.util.spec_from_file_location(
    "evals_retrieval", Path(__file__).with_name("retrieval.py")
)
assert _spec and _spec.loader
retrieval = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = retrieval  # dataclasses resolve their module by name
_spec.loader.exec_module(retrieval)


class Fixed:
    def __init__(self, answers: dict[str, list[str]]) -> None:
        self.answers = answers

    async def search(self, tenant_id: str, query: str, *, top_k: int = 5) -> list[RetrievedChunk]:
        return [RetrievedChunk(uuid.uuid4(), u, "", "", "", 1.0, 1.0) for u in self.answers[query]][
            :top_k
        ]


async def test_recall_and_mrr() -> None:
    items = [
        retrieval.GoldenItem("q1", ["u1"]),  # rank 1
        retrieval.GoldenItem("q2", ["u2"]),  # rank 2
        retrieval.GoldenItem("q3", ["u3"]),  # miss
        retrieval.GoldenItem("refuse", []),  # excluded
    ]
    r = Fixed({"q1": ["u1", "x"], "q2": ["x", "u2"], "q3": ["x", "y"], "refuse": []})
    report = await retrieval.evaluate(r, "t", items, k=5)
    assert report.answerable == 3
    assert abs(report.recall_at_k - 2 / 3) < 1e-9
    assert abs(report.mrr - (1 + 0.5) / 3) < 1e-9
    assert report.misses == ["q3"]


def test_golden_file_loads() -> None:
    items = retrieval.load_golden(Path(__file__).parent / "golden" / "demo-store.yaml")
    assert len(items) >= 5
