from __future__ import annotations

import pytest

from domain.knowledge.chunking import Section, chunk_sections, estimate_tokens


def words(n: int, prefix: str = "w") -> str:
    return " ".join(f"{prefix}{i}" for i in range(n))


def test_small_sections_merge_and_keep_first_path() -> None:
    chunks = chunk_sections(
        [Section(("Help", "Returns"), words(40)), Section(("Help", "Refunds"), words(40))],
        min_tokens=120,
    )
    assert len(chunks) == 1
    assert chunks[0].section_path == "Help > Returns"
    assert "Refunds:" in chunks[0].text  # later heading kept inline for context


def test_long_section_splits_within_bounds_with_overlap() -> None:
    paras = "\n\n".join(words(60, prefix=f"p{i}x") for i in range(20))
    chunks = chunk_sections(
        [Section(("Guide",), paras)], target_tokens=300, max_tokens=500, min_tokens=100
    )
    assert len(chunks) > 3
    assert all(c.token_estimate <= 500 for c in chunks)
    # overlap: the tail of chunk N starts chunk N+1 (~12% of target)
    first_unit = chunks[1].text.split("\n\n")[0]
    assert chunks[0].text.endswith(first_unit)
    assert 20 <= len(first_unit.split()) <= 40
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_giant_paragraph_is_split_to_respect_max() -> None:
    chunks = chunk_sections([Section((), words(3000))], target_tokens=400, max_tokens=600)
    assert all(estimate_tokens(c.text) <= 600 for c in chunks)


def test_hash_is_stable_and_content_sensitive() -> None:
    a = chunk_sections([Section(("A",), words(50))])
    b = chunk_sections([Section(("A",), words(50))])
    c = chunk_sections([Section(("A",), words(51))])
    assert a[0].content_hash == b[0].content_hash != c[0].content_hash


def test_bad_params() -> None:
    with pytest.raises(ValueError):
        chunk_sections([], target_tokens=100, max_tokens=50)
