"""Conversation history as passed between the store and the turn use case."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class HistoryTurn:
    role: Literal["user", "assistant"]
    content: str
