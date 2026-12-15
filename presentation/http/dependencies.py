"""Request-scoped dependencies: services, session authentication, current user, use cases."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, Request

from application.conversation.commands import (
    ArchiveConversation,
    CreateConversation,
    DeleteConversation,
    SubmitFeedback,
)
from application.conversation.ports import ConversationDeps, CurrentUserService
from application.conversation.queries import (
    GetConversation,
    GetConversationHistory,
    ListConversations,
)
from application.conversation.send_message import SendMessage
from application.conversation.sessions import FixedUser
from application.shared.request_context import bind_tenant
from application.tenancy.rate_limit import ClientAddress
from application.tenancy.sessions import AuthenticatedSession
from presentation.http.services import HttpServices


def services(request: Request) -> HttpServices:
    svc: HttpServices = request.app.state.services
    return svc


Svc = Annotated[HttpServices, Depends(services)]


def client_of(request: Request) -> ClientAddress:
    """The request's peer address and ``X-Forwarded-For``; the throttle decides what to trust."""
    remote = request.client.host if request.client else None
    return ClientAddress(remote, request.headers.get("x-forwarded-for"))


def enforce_rate_limit(request: Request, svc: HttpServices, bucket: str, tenant_id: str) -> None:
    """Raises ``RateLimited`` (HTTP 429) once the client reaches the tenant's limit."""
    svc.throttle.check(bucket, tenant_id, client_of(request))


def require_session(
    request: Request,
    svc: Svc,
    authorization: Annotated[str | None, Header()] = None,
) -> AuthenticatedSession:
    """Session auth; failures raise ``SessionUnauthorized``/``SessionForbidden`` (401/403)."""
    claims = svc.authenticate.execute(authorization, request.headers.get("origin"))
    bind_tenant(claims.tenant_id)
    return claims


Session = Annotated[AuthenticatedSession, Depends(require_session)]


def current_user(session: Session) -> FixedUser:
    """``CurrentUserService`` for one request: the visitor named by the session token."""
    return FixedUser.visitor(session.tenant_id, session.user_id)


CurrentUser = Annotated[FixedUser, Depends(current_user)]


def _use_case[T](
    factory: Callable[[ConversationDeps, CurrentUserService], T],
) -> Callable[[HttpServices, FixedUser], T]:
    def build(svc: Svc, user: CurrentUser) -> T:
        return factory(svc.conversation_deps, user)

    return build


CreateConversationUC = Annotated[CreateConversation, Depends(_use_case(CreateConversation))]
ListConversationsUC = Annotated[ListConversations, Depends(_use_case(ListConversations))]
GetConversationUC = Annotated[GetConversation, Depends(_use_case(GetConversation))]
HistoryUC = Annotated[GetConversationHistory, Depends(_use_case(GetConversationHistory))]
ArchiveConversationUC = Annotated[ArchiveConversation, Depends(_use_case(ArchiveConversation))]
DeleteConversationUC = Annotated[DeleteConversation, Depends(_use_case(DeleteConversation))]
SendMessageUC = Annotated[SendMessage, Depends(_use_case(SendMessage))]
SubmitFeedbackUC = Annotated[SubmitFeedback, Depends(_use_case(SubmitFeedback))]
