"""Turn-global source numbering for skill results."""

from __future__ import annotations

import re

from domain.skills.contract import CITE_PLACEHOLDER, Citation, SkillResult

# Literal "[3]"-style markers inside crawled text would be confused with our citations.
_LITERAL_MARKER = re.compile(r"\[(\d{1,3})\]")


class SourceRegistry:
    """Assigns numbers 1..n to sources across all tool calls in one answer."""

    def __init__(self) -> None:
        self._by_number: dict[int, Citation] = {}
        self._by_url: dict[str, int] = {}

    def __len__(self) -> int:
        return len(self._by_number)

    def get(self, number: int) -> Citation | None:
        return self._by_number.get(number)

    def urls(self) -> set[str]:
        return set(self._by_url)

    def _number_for(self, citation: Citation) -> int:
        existing = self._by_url.get(citation.url)
        if existing is not None:
            return existing
        number = len(self._by_number) + 1
        self._by_number[number] = citation
        self._by_url[citation.url] = number
        return number

    def render(self, result: SkillResult) -> str:
        """Replace ``{{cite:i}}`` placeholders with ``[n]`` and register the sources."""
        content = _LITERAL_MARKER.sub(r"(\1)", result.content)
        numbers = [self._number_for(c) for c in result.citations]

        def _sub(match: re.Match[str]) -> str:
            idx = int(match.group(1))
            return f"[{numbers[idx]}]" if 0 <= idx < len(numbers) else ""

        return CITE_PLACEHOLDER.sub(_sub, content)
