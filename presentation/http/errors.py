"""Maps application errors (conversation use cases, session auth) to HTTP in one place.

The use cases translate domain rule violations into application errors, so this layer
never sees domain exception types. Another visitor's conversation is a
``ConversationNotFound`` exactly like a missing one, so ids cannot be probed.
"""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from application.conversation.errors import (
    ApplicationError,
    Conflict,
    ConversationArchived,
    InvalidState,
    MessageTooLong,
    NotFound,
    RuleViolated,
    ValidationFailed,
)
from application.tenancy.rate_limit import RateLimited
from application.tenancy.sessions import SessionForbidden, SessionUnauthorized

# Most specific first: the first matching class wins.
_MAP: list[tuple[type[Exception], int, str, str | None]] = [
    (SessionUnauthorized, status.HTTP_401_UNAUTHORIZED, "unauthorized", None),
    (SessionForbidden, status.HTTP_403_FORBIDDEN, "forbidden", None),
    (RateLimited, status.HTTP_429_TOO_MANY_REQUESTS, "rate_limited", "rate limit exceeded"),
    (MessageTooLong, status.HTTP_413_CONTENT_TOO_LARGE, "message_too_long", "message too long"),
    (RuleViolated, status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid", None),
    (ValidationFailed, status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_failed", None),
    (NotFound, status.HTTP_404_NOT_FOUND, "not_found", "not found"),
    (
        ConversationArchived,
        status.HTTP_409_CONFLICT,
        "conversation_archived",
        "conversation is archived",
    ),
    (InvalidState, status.HTTP_409_CONFLICT, "invalid_state", None),
    (Conflict, status.HTTP_409_CONFLICT, "conflict", None),
]


async def _handle(request: Request, exc: Exception) -> JSONResponse:
    for cls, code, slug, detail in _MAP:
        if isinstance(exc, cls):
            return JSONResponse({"detail": detail or str(exc), "code": slug}, status_code=code)
    raise exc  # pragma: no cover - only registered for the classes above


def register_exception_handlers(app: FastAPI) -> None:
    for cls in (ApplicationError, SessionUnauthorized, SessionForbidden, RateLimited):
        app.add_exception_handler(cls, _handle)
