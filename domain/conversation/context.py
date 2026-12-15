"""Domain service: which earlier messages the model sees as conversation context."""

from __future__ import annotations

from collections.abc import Sequence

from domain.conversation.conversation import Message
from domain.conversation.history import HistoryTurn
from domain.conversation.values import MessageStatus, Role


def select_context(messages: Sequence[Message], *, turns: int) -> list[HistoryTurn]:
    """The last ``turns`` exchanges, oldest first.

    Failed messages are left out: they never got an answer, and resending them to the
    model would make it answer an old question instead of the current one.
    """
    if turns <= 0:
        return []
    usable = sorted(
        (m for m in messages if m.status is MessageStatus.COMPLETE), key=lambda m: m.seq
    )[-turns * 2 :]
    return [
        HistoryTurn(role="user" if m.role is Role.USER else "assistant", content=m.content)
        for m in usable
    ]
