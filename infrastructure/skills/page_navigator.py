"""page_navigator: map an intent to curated deep links from the manifest."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import ClassVar

from pydantic import BaseModel, Field

from domain.skills.contract import Citation, SkillContext, SkillResult, cite


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).strip()


def _score(topic: str, key: str) -> float:
    t, k = _norm(topic), _norm(key.replace("_", " "))
    t_words, k_words = set(t.split()), set(k.split())
    overlap = len(t_words & k_words) / max(1, len(k_words))
    return max(overlap, SequenceMatcher(None, t, k).ratio())


class PageNavigatorArgs(BaseModel):
    topic: str = Field(
        min_length=1,
        max_length=120,
        description="What page the user wants, in a few words, e.g. 'returns policy', 'pricing'.",
    )


class PageNavigatorSkill:
    name: ClassVar[str] = "page_navigator"
    description: ClassVar[str] = (
        "Find the official page for a topic (e.g. pricing, returns, contact, account settings) "
        "so you can give the user a direct link. Use it when the user asks where something is "
        "or would benefit from a link."
    )
    input_schema: ClassVar[type[BaseModel]] = PageNavigatorArgs
    requires_auth: ClassVar[bool] = False
    required_scopes: ClassVar[list[str]] = []
    side_effects: ClassVar[bool] = False

    def __init__(self, *, match_threshold: float = 0.6, max_links: int = 3) -> None:
        self._threshold = match_threshold
        self._max_links = max_links

    async def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        assert isinstance(args, PageNavigatorArgs)
        links: dict[str, str] = {k: str(v) for k, v in (ctx.config.get("links") or {}).items()}
        if not links:
            return SkillResult(content="No curated links are configured for this site.")
        ranked = sorted(links.items(), key=lambda kv: _score(args.topic, kv[0]), reverse=True)
        matches = [kv for kv in ranked if _score(args.topic, kv[0]) >= self._threshold]
        if matches:
            chosen = matches[: self._max_links]
            header = "Matching pages:"
        else:
            chosen = ranked
            header = "No exact match. All curated pages (pick one only if it truly fits):"
        citations = [Citation(title=key.replace("_", " ").title(), url=url) for key, url in chosen]
        lines = [
            f"- {key.replace('_', ' ')}: {url} {cite(i)}" for i, (key, url) in enumerate(chosen)
        ]
        return SkillResult(content="\n".join([header, *lines]), citations=citations)
