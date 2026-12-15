"""Application errors: why a request could not be served.

The conversation use cases raise only these. Domain rule violations are translated at the
use-case boundary (``translates_domain_errors``), so the presentation layer maps application
errors to its protocol without knowing the domain's exception types.
"""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable

from domain.conversation.errors import (
    ConversationAccessDenied,
    ConversationArchivedError,
    DomainError,
    InvalidStateTransition,
    InvariantViolation,
    MessageNotRateable,
)


class ApplicationError(Exception):
    pass


class ValidationFailed(ApplicationError, ValueError):
    pass


class MessageTooLong(ValidationFailed):
    pass


class RuleViolated(ValidationFailed):
    """The input would break a domain invariant."""


class NotFound(ApplicationError, LookupError):
    pass


class ConversationNotFound(NotFound):
    """Missing, or owned by another visitor: both look the same so ids cannot be probed."""


class MessageNotFound(NotFound):
    pass


class Conflict(ApplicationError):
    """The request is valid but the current state does not allow it."""


class ConversationArchived(Conflict):
    pass


class InvalidState(Conflict):
    pass


def translate_domain_error(exc: DomainError) -> ApplicationError:
    if isinstance(exc, ConversationAccessDenied):
        return ConversationNotFound(str(exc))
    if isinstance(exc, MessageNotRateable):
        return MessageNotFound(str(exc))
    if isinstance(exc, ConversationArchivedError):
        return ConversationArchived(str(exc))
    if isinstance(exc, InvalidStateTransition):
        return InvalidState(str(exc))
    if isinstance(exc, InvariantViolation):
        return RuleViolated(str(exc))
    return Conflict(str(exc))


def translates_domain_errors[**P, R](
    fn: Callable[P, Awaitable[R]],
) -> Callable[P, Awaitable[R]]:
    """Use-case boundary: a ``DomainError`` leaves as the matching ``ApplicationError``."""

    @functools.wraps(fn)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await fn(*args, **kwargs)
        except DomainError as exc:
            raise translate_domain_error(exc) from exc

    return wrapper
