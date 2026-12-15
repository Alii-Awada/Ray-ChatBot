"""Records token usage per assistant reply (input for Phase 2 quota enforcement)."""

from __future__ import annotations

import uuid

from domain.conversation.values import TokenUsage
from infrastructure.shared.database import Database


class PgTokenUsageService:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def record(
        self,
        tenant_id: str,
        conversation_id: uuid.UUID,
        message_id: uuid.UUID,
        usage: TokenUsage,
    ) -> None:
        async with self._db.tenant_tx(tenant_id) as conn:
            await conn.execute(
                """
                INSERT INTO token_usage (tenant_id, conversation_id, message_id, model,
                                         prompt_tokens, completion_tokens)
                VALUES ($1, $2, $3, $4, $5, $6)
                """,
                tenant_id,
                conversation_id,
                message_id,
                usage.model,
                usage.prompt_tokens,
                usage.completion_tokens,
            )
