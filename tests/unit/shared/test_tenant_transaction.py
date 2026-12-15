"""``TenantTransaction`` finishes once: a failed commit is not followed by a rollback."""

from __future__ import annotations

from typing import Any, cast

import pytest

from infrastructure.shared.database import TenantTransaction


class _FailingCommit:
    """Like asyncpg: after a failed commit, a rollback raises an unrelated error."""

    def __init__(self) -> None:
        self.rollbacks = 0

    async def commit(self) -> None:
        raise ConnectionResetError("lost the server during COMMIT")

    async def rollback(self) -> None:
        self.rollbacks += 1
        raise RuntimeError("cannot rollback; the transaction is in error state")


async def test_a_failed_commit_surfaces_its_own_error() -> None:
    raw = _FailingCommit()
    tx = TenantTransaction(cast(Any, None), cast(Any, raw))
    with pytest.raises(ConnectionResetError):
        try:
            await tx.commit()
        finally:
            await tx.rollback()  # what the unit of work does on the way out
    assert raw.rollbacks == 0
    with pytest.raises(RuntimeError, match="already finished"):
        await tx.commit()
