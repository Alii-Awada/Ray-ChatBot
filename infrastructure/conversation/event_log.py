"""Publishes domain events to the structured log.

A queue-backed publisher (Phase 2, Arq/Redis) can replace this without touching the
use cases: they only see the ``DomainEventPublisher`` port.
"""

from __future__ import annotations

import dataclasses
import logging
import uuid
from collections.abc import Sequence
from datetime import datetime
from enum import Enum

from domain.conversation.events import DomainEvent

logger = logging.getLogger("domain_events")


def _plain(value: object) -> object:
    if isinstance(value, uuid.UUID | datetime):
        return value.isoformat() if isinstance(value, datetime) else str(value)
    if isinstance(value, Enum):
        return value.value
    return value


class LoggingEventPublisher:
    async def publish(self, events: Sequence[DomainEvent]) -> None:
        for event in events:
            fields = {f.name: _plain(getattr(event, f.name)) for f in dataclasses.fields(event)}
            fields.pop("tenant_id", None)  # already on every log line via tenant_id_var
            logger.info(event.name, extra={"event": fields})
