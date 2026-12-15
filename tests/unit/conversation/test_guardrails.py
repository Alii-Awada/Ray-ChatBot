from __future__ import annotations

import pytest

from domain.conversation.citations import SourceRegistry
from domain.conversation.guardrails import (
    ScopeVerdict,
    apply_guardrails,
    decide_outcome,
    out_of_scope,
    strip_citation_markers,
)
from domain.skills.contract import Citation, SkillResult, cite
from infrastructure.shared.logging import redact

HOSTS = {"acme.com"}


def registry_with(*urls: str) -> SourceRegistry:
    reg = SourceRegistry()
    reg.render(
        SkillResult(
            content=" ".join(cite(i) for i in range(len(urls))),
            citations=[Citation(title=u, url=u) for u in urls],
        )
    )
    return reg


def test_render_numbers_sources_globally_and_dedupes_urls() -> None:
    reg = SourceRegistry()
    first = reg.render(
        SkillResult(
            content=f"a {cite(0)} b {cite(1)} see [7]",
            citations=[
                Citation(title="A", url="https://acme.com/a"),
                Citation(title="B", url="https://acme.com/b"),
            ],
        )
    )
    second = reg.render(
        SkillResult(
            content=f"c {cite(0)} d {cite(1)} bad {cite(9)}",
            citations=[
                Citation(title="B", url="https://acme.com/b"),
                Citation(title="C", url="https://acme.com/c"),
            ],
        )
    )
    assert first == "a [1] b [2] see (7)"  # literal [7] from crawled text neutralized
    assert second == "c [2] d [3] bad "
    assert len(reg) == 3


def test_invalid_citations_removed_valid_kept() -> None:
    reg = registry_with("https://acme.com/returns")
    res = apply_guardrails("Returns take 30 days [1]. Also [4].", reg, HOSTS)
    assert res.text == "Returns take 30 days [1]. Also ."
    assert res.removed_citations == [4]
    assert [n for n, _ in res.citations] == [1] and res.grounded


def test_links_restricted_to_tenant_hosts_and_images_stripped() -> None:
    reg = registry_with("https://partner.net/doc")
    answer = (
        "See [our page](https://www.acme.com/returns) and [this](https://evil.io/x?q=secret). "
        "Visit https://evil.io/steal. Cited https://partner.net/doc works. "
        "![img](https://evil.io/pixel.png?d=leak)"
    )
    res = apply_guardrails(answer, reg, HOSTS)
    assert "https://www.acme.com/returns" in res.text  # subdomain of allowed host
    assert "evil.io" not in res.text
    assert "[this]" not in res.text and "this" in res.text
    assert "[link removed]." in res.text
    assert "https://partner.net/doc" in res.text  # a cited source is allowed
    assert not res.grounded  # no [n] used
    assert len(res.removed_links) == 2  # images are stripped separately


def test_lookalike_host_rejected() -> None:
    res = apply_guardrails("Go to https://acme.com.evil.io/login", SourceRegistry(), HOSTS)
    assert "evil" not in res.text


def test_strip_citation_markers_for_history() -> None:
    assert strip_citation_markers("Thirty days [1] or [2].") == "Thirty days or ."


def test_log_redaction() -> None:
    text = "mail jane.doe@x.com card 4111 1111 1111 1111 phone (514) 555-1234 Bearer abc.def"
    out = redact(text)
    assert "jane" not in out and "4111" not in out and "555" not in out and "abc.def" not in out


@pytest.mark.parametrize(
    "text",
    [
        "```js\nconsole.log(1)\n```",
        "def add(a, b):\n    return a + b",
        "import os\nos.listdir()",
        "const x = 5;",
        "SELECT name FROM users WHERE id = 1",
        "public static void main(String[] args)",
    ],
)
def test_code_is_out_of_scope(text: str) -> None:
    assert out_of_scope(text, has_sources=True)


@pytest.mark.parametrize(
    "text",
    [
        "You can return items within 30 days [1].\nlet me know if you need more help.",
        "Function: the blender has 3 speeds [1]. Class: kitchen appliances.",
        "Shipping is free from $50 [2]. Import duties may apply for international orders.",
        "x" * 2000,  # long but grounded
    ],
)
def test_store_answers_are_in_scope(text: str) -> None:
    assert not out_of_scope(text, has_sources=True)


def test_ungrounded_answers_must_be_short() -> None:
    assert not out_of_scope("Hi! How can I help?", has_sources=False)
    assert out_of_scope("word " * 100, has_sources=False)


LONG = "word " * 100  # an ungrounded answer this long came from the model's own knowledge


@pytest.mark.parametrize(
    ("answer", "has_sources", "refused", "verdict", "expected"),
    [
        ("Run print(1) in Python.", True, False, None, "off_topic"),
        (LONG, False, False, None, "off_topic"),
        ("Within 30 days [1].", True, False, None, "answer"),
        ("Sorry, I only answer questions about this store.", True, True, None, "off_topic"),
        ("Paris.", False, False, None, "ask_judge"),
        ("Paris.", False, False, "other", "off_topic"),
        ("Hi! How can I help?", False, False, "chat", "answer"),
        ("Sorry, I only answer questions about this store.", False, True, "chat", "off_topic"),
        ("Yes, we sell gift cards.", False, False, "store", "not_found"),
    ],
)
def test_strict_scope_outcome(
    answer: str,
    has_sources: bool,
    refused: bool,
    verdict: ScopeVerdict | None,
    expected: str,
) -> None:
    decision = decide_outcome(
        answer, has_sources=has_sources, model_refused=refused, verdict=verdict
    )
    assert decision.outcome == expected
