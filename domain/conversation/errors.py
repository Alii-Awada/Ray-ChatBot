"""Domain errors: a business rule of the conversation context was broken."""

from __future__ import annotations


class DomainError(Exception):
    """Base class for every rule violation raised by the conversation domain."""


class InvariantViolation(DomainError, ValueError):
    """An entity or value object would be created in an invalid state."""


class InvalidStateTransition(DomainError):
    """A conversation or message cannot move from its current state to the requested one."""


class ConversationArchivedError(DomainError):
    """An archived conversation does not accept new messages."""


class ConversationAccessDenied(DomainError):
    """The conversation belongs to another user."""


class MessageNotRateable(DomainError):
    """Only an assistant reply of the conversation itself can be rated."""
