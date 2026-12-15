"""HTTP interface: FastAPI routes, request schemas, rate limiting.

Sections:

- services: What the HTTP layer needs from the composition root.
- dependencies: Request-scoped dependencies: services, session authentication, current user, use
  cases.
- schemas: Request and response DTOs of the HTTP API (the wire format, separate from the domain).
- sse: Server-Sent Events: maps ``SendMessage`` events to the stream the widget reads.
- conversations: Conversations REST API, for the session's visitor.
- errors: Maps application errors (conversation use cases, session auth) to HTTP in one place.
- middleware: HTTP middleware: per-request context (request id), per-tenant CORS, and a JSON 500.
- routes: Widget API: /v1/session, /v1/chat (SSE), /v1/feedback, and health probes.
- app: FastAPI application factory for the chat API.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime
from typing import Annotated, Any, Literal, Protocol

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from application.conversation import (
    ApplicationError,
    ArchiveConversation,
    Conflict,
    ConversationArchived,
    ConversationDeps,
    ConversationView,
    CreateConversation,
    CurrentUserService,
    DeleteConversation,
    FixedUser,
    GetConversation,
    GetConversationHistory,
    InvalidState,
    ListConversations,
    MessageTooLong,
    MessageView,
    NotFound,
    PendingReply,
    ProductSuggestions,
    ReplyCompleted,
    ReplyDelta,
    ReplyFailed,
    RuleViolated,
    SendMessage,
    StartSession,
    SubmitFeedback,
    ToolActivity,
    ValidationFailed,
    clean_message,
)
from application.shared import CheckReadiness, begin_request, bind_tenant, current_request_id
from application.tenancy import (
    AuthenticatedSession,
    AuthenticateSession,
    ClientAddress,
    RateLimited,
    SessionForbidden,
    SessionUnauthorized,
    TenantRegistry,
    ThrottleRequests,
)

# ---- services ----------------------------------------------------------------------------------
# The presentation layer depends on this protocol, not on ``app.bootstrap``, so it never
# sees infrastructure types; ``app.bootstrap.AppServices`` satisfies it.


class HttpServices(Protocol):
    @property
    def tenants(self) -> TenantRegistry: ...
    @property
    def conversation_deps(self) -> ConversationDeps: ...
    @property
    def start_session(self) -> StartSession: ...
    @property
    def authenticate(self) -> AuthenticateSession: ...
    @property
    def readiness(self) -> CheckReadiness: ...
    @property
    def throttle(self) -> ThrottleRequests: ...


# ---- dependencies ------------------------------------------------------------------------------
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


# ---- schemas -----------------------------------------------------------------------------------
def _clean_text(v: str) -> str:
    v = clean_message(v)  # SendMessage cleans again; this keeps the 422 for blank input
    if not v:
        raise ValueError("message is empty")
    return v


# ---- widget session API (/v1) ------------------------------------------------------


class SessionRequest(BaseModel):
    widget_key: str = Field(min_length=16, max_length=128)
    locale: str | None = Field(default=None, max_length=10)


class SessionResponse(BaseModel):
    session_token: str
    expires_in: int
    conversation_id: uuid.UUID
    branding: dict[str, Any]
    languages: list[str]


class BrandingResponse(BaseModel):
    branding: dict[str, Any]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    order: dict[str, Any] | None = Field(
        default=None,
        description="The visitor's cart and recent orders as the website shares them "
        "({cart: [{id, name, price, qty}], orders: [{number, placed_at, mode, when, status, "
        "cancellable, items, total}]}), read by the view_order skill. Optional; a malformed "
        "one is ignored. Other fields (names, phones, addresses) are dropped.",
    )

    @field_validator("message")
    @classmethod
    def _clean(cls, v: str) -> str:
        return _clean_text(v)


class FeedbackCreate(BaseModel):
    """A thumbs up or down on one assistant reply, with an optional comment."""

    rating: int = Field(description="1 = thumbs up, -1 = thumbs down")
    comment: str | None = Field(default=None, max_length=1000)

    @field_validator("rating")
    @classmethod
    def _rating(cls, v: int) -> int:
        if v not in (1, -1):
            raise ValueError("rating must be 1 or -1")
        return v


class FeedbackRequest(FeedbackCreate):
    """Widget feedback; the conversation defaults to the session's own."""

    message_id: uuid.UUID
    conversation_id: uuid.UUID | None = Field(
        default=None, description="Defaults to the session's conversation"
    )


# ---- conversations API (/api/conversations) ----------------------------------------


class MessageCreate(BaseModel):
    content: str = Field(min_length=1)

    @field_validator("content")
    @classmethod
    def _clean(cls, v: str) -> str:
        return _clean_text(v)


class ConversationOut(BaseModel):
    id: uuid.UUID
    status: Literal["active", "archived"]
    message_count: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, view: ConversationView) -> ConversationOut:
        return cls(
            id=view.id,
            status=view.status.value,
            message_count=view.message_count,
            created_at=view.created_at,
            updated_at=view.updated_at,
        )


class ConversationListOut(BaseModel):
    items: list[ConversationOut]


class CitationOut(BaseModel):
    n: int
    title: str
    url: str


class MessageOut(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    seq: int
    role: Literal["user", "assistant"]
    content: str
    status: Literal["complete", "failed"]
    citations: list[CitationOut]
    grounded: bool | None
    created_at: datetime

    @classmethod
    def of(cls, view: MessageView) -> MessageOut:
        return cls(
            id=view.id,
            conversation_id=view.conversation_id,
            seq=view.seq,
            role=view.role.value,
            content=view.content,
            status=view.status.value,
            citations=[CitationOut(n=c.n, title=c.title, url=c.url) for c in view.citations],
            grounded=view.grounded,
            created_at=view.created_at,
        )


class MessageListOut(BaseModel):
    items: list[MessageOut]


class ErrorOut(BaseModel):
    detail: str
    code: str


# ---- sse ---------------------------------------------------------------------------------------
# Events: ``status`` {tool}, ``token`` {text}, ``products`` {items: [{sku, name, price,
# url}], checkout_url} (products the visitor can add to the site's cart with one click), then
# ``final`` {message_id, text, citations, grounded} or ``error`` {message}.

_STREAM_ERRORS = {
    "unavailable": "The assistant is temporarily unavailable.",
    "internal": "Something went wrong. Please try again.",
}


def sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


async def _frames(pending: PendingReply) -> AsyncIterator[bytes]:
    async for event in pending.events():
        if isinstance(event, ReplyDelta):
            yield sse("token", {"text": event.text})
        elif isinstance(event, ToolActivity):
            yield sse("status", {"tool": event.tool})
        elif isinstance(event, ProductSuggestions):
            yield sse(
                "products",
                {
                    "items": [
                        {"sku": i.sku, "name": i.name, "price": i.price, "url": i.url}
                        for i in event.items
                    ],
                    "checkout_url": event.checkout_url,
                },
            )
        elif isinstance(event, ReplyCompleted):
            msg = event.message
            yield sse(
                "final",
                {
                    "message_id": str(msg.id),
                    "text": msg.content,
                    "citations": [
                        {"n": c.n, "title": c.title, "url": c.url} for c in msg.citations
                    ],
                    "grounded": bool(msg.grounded),
                },
            )
        elif isinstance(event, ReplyFailed):
            yield sse(
                "error",
                {
                    "message": _STREAM_ERRORS[event.reason],
                    "user_message_id": str(event.user_message_id),
                },
            )


def reply_stream(pending: PendingReply) -> StreamingResponse:
    return StreamingResponse(
        _frames(pending),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


# ---- conversations -----------------------------------------------------------------------------
# Authentication is the widget session token (Bearer, origin-bound). A visitor sees only
# the conversations they own; any other id answers 404.

_CONVERSATION_ERRORS: dict[int | str, dict[str, object]] = {
    404: {"model": ErrorOut, "description": "Conversation not found (or not yours)"},
}
conversations_router = APIRouter(
    prefix="/api/conversations", tags=["conversations"], responses=_CONVERSATION_ERRORS
)


@conversations_router.post("", status_code=status.HTTP_201_CREATED, response_model=ConversationOut)
async def create_conversation(
    request: Request, svc: Svc, user: CurrentUser, create: CreateConversationUC
) -> ConversationOut:
    enforce_rate_limit(request, svc, "session", user.current().tenant_id)
    return ConversationOut.of(await create.execute())


@conversations_router.get("", response_model=ConversationListOut)
async def list_conversations(
    list_uc: ListConversationsUC, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> ConversationListOut:
    return ConversationListOut(
        items=[ConversationOut.of(v) for v in await list_uc.execute(limit=limit)]
    )


@conversations_router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(conversation_id: uuid.UUID, get: GetConversationUC) -> ConversationOut:
    return ConversationOut.of(await get.execute(conversation_id))


@conversations_router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: uuid.UUID, delete: DeleteConversationUC) -> None:
    await delete.execute(conversation_id)


@conversations_router.post(
    "/{conversation_id}/archive",
    response_model=ConversationOut,
    responses={409: {"model": ErrorOut, "description": "Already archived"}},
)
async def archive_conversation(
    conversation_id: uuid.UUID, archive: ArchiveConversationUC
) -> ConversationOut:
    return ConversationOut.of(await archive.execute(conversation_id))


@conversations_router.post(
    "/{conversation_id}/messages",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {}}, "description": "The reply, as SSE"},
        409: {"model": ErrorOut, "description": "Conversation is archived"},
        413: {"model": ErrorOut, "description": "Message too long"},
    },
)
async def post_message(
    conversation_id: uuid.UUID,
    body: MessageCreate,
    request: Request,
    svc: Svc,
    user: CurrentUser,
    send: SendMessageUC,
) -> StreamingResponse:
    enforce_rate_limit(request, svc, "chat", user.current().tenant_id)
    pending = await send.execute(conversation_id, body.content)
    return reply_stream(pending)


@conversations_router.get("/{conversation_id}/messages", response_model=MessageListOut)
async def list_messages(
    conversation_id: uuid.UUID,
    history: HistoryUC,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: Annotated[
        int | None, Query(ge=1, description="Only messages with seq < before")
    ] = None,
) -> MessageListOut:
    views = await history.execute(conversation_id, limit=limit, before_seq=before)
    return MessageListOut(items=[MessageOut.of(v) for v in views])


@conversations_router.post(
    "/{conversation_id}/messages/{message_id}/feedback",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": ErrorOut, "description": "Not an assistant reply of yours"}},
)
async def rate_message(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: FeedbackCreate,
    submit: SubmitFeedbackUC,
) -> None:
    """Rate one assistant reply of the conversation (thumbs up or down, optional comment)."""
    await submit.execute(conversation_id, message_id, body.rating, body.comment)


# ---- errors ------------------------------------------------------------------------------------
# The use cases translate domain rule violations into application errors, so this layer
# never sees domain exception types. Another visitor's conversation is a
# ``ConversationNotFound`` exactly like a missing one, so ids cannot be probed.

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


# ---- middleware --------------------------------------------------------------------------------
# An unhandled exception becomes ``{"detail": "internal error", "code": "internal"}`` here,
# not in a Starlette handler: those run outside this middleware, so the response would lose
# its ``X-Request-ID`` (the id to look the traceback up with) and its CORS headers.

logger = logging.getLogger("http")

_CORS_HEADERS = {
    "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Authorization, Content-Type",
    "Access-Control-Max-Age": "600",
    "Vary": "Origin",
}


async def context_and_cors(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    begin_request(request.headers.get("x-request-id") or uuid.uuid4().hex)
    origin = request.headers.get("origin")
    svc: HttpServices | None = getattr(request.app.state, "services", None)
    # Origins are per tenant, so CORS is answered dynamically from the manifests.
    # This only tells browsers what may *read* responses; authorization is enforced
    # in the routes (widget key + origin binding).
    allowed = bool(origin and svc and svc.tenants.is_known_origin(origin))
    if request.method == "OPTIONS" and request.headers.get("access-control-request-method"):
        if not allowed:
            return Response(status_code=403)
        return Response(
            status_code=204,
            headers={**_CORS_HEADERS, "Access-Control-Allow-Origin": origin or ""},
        )
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("unhandled_error", extra={"path": request.url.path})
        response = JSONResponse(
            {"detail": "internal error", "code": "internal"},
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    if allowed and origin:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
    response.headers["X-Request-ID"] = current_request_id()
    return response


# ---- routes ------------------------------------------------------------------------------------
# Thin controllers: they authenticate, rate-limit and translate; every workflow is an
# application use case.

widget_router = APIRouter()


@widget_router.get("/healthz", include_in_schema=False)
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@widget_router.get("/readyz", include_in_schema=False)
async def readyz(svc: Svc) -> dict[str, Any]:
    checks = await svc.readiness.execute()
    if not all(checks.values()):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, checks)
    return checks


@widget_router.post("/v1/session", response_model=SessionResponse, tags=["widget"])
async def create_session(body: SessionRequest, request: Request, svc: Svc) -> SessionResponse:
    """Start a widget session: a new visitor identity and its first conversation."""
    started = await svc.start_session.execute(
        body.widget_key, request.headers.get("origin"), client_of(request)
    )
    return SessionResponse(
        session_token=started.token,
        expires_in=started.expires_in,
        conversation_id=started.conversation_id,
        branding=started.manifest.branding.model_dump(),
        languages=started.manifest.persona.languages,
    )


@widget_router.get("/v1/branding", response_model=BrandingResponse, tags=["widget"])
async def widget_branding(
    request: Request,
    svc: Svc,
    widget_key: Annotated[str, Query(min_length=16, max_length=128)],
) -> BrandingResponse:
    """The widget's look, so it matches the site before any chat: read-only, checked like
    ``/v1/session`` (widget key + allowed Origin), and it creates no visitor or conversation."""
    admitted = svc.start_session.admit(widget_key, request.headers.get("origin"))
    enforce_rate_limit(request, svc, "branding", admitted.manifest.tenant_id)
    return BrandingResponse(branding=admitted.manifest.branding.model_dump())


@widget_router.post("/v1/chat", tags=["widget"])
async def chat(
    body: ChatRequest, request: Request, svc: Svc, claims: Session, send: SendMessageUC
) -> StreamingResponse:
    """Send a message to the session's conversation; the reply streams as SSE."""
    enforce_rate_limit(request, svc, "chat", claims.tenant_id)
    pending = await send.execute(claims.conversation_id, body.message, order=body.order)
    return reply_stream(pending)


@widget_router.post("/v1/feedback", status_code=status.HTTP_204_NO_CONTENT, tags=["widget"])
async def feedback(body: FeedbackRequest, claims: Session, submit: SubmitFeedbackUC) -> None:
    """Rate an assistant reply: in the session's conversation unless ``conversation_id`` is set."""
    conversation_id = body.conversation_id or claims.conversation_id
    await submit.execute(conversation_id, body.message_id, body.rating, body.comment)


# ---- app ---------------------------------------------------------------------------------------
# The app depends only on ``HttpServices``. Who builds those services, and how long they
# live, is decided by the caller: the composition root passes its dependency-injection
# container, tests pass ready-made services with ``provided_services``.

# Opens the services for the app's lifetime (startup to shutdown).
ServicesProvider = Callable[[], AbstractAsyncContextManager[HttpServices]]


def provided_services(services: HttpServices) -> ServicesProvider:
    """Services the caller already owns; the app neither builds nor closes them."""

    @asynccontextmanager
    async def provide() -> AsyncIterator[HttpServices]:
        yield services

    return provide


def create_app(services: ServicesProvider, *, docs_enabled: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with services() as svc:
            app.state.services = svc
            yield

    app = FastAPI(
        title="Chatbot Chat API",
        version="0.2.0",
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
    )
    app.middleware("http")(context_and_cors)
    register_exception_handlers(app)
    app.include_router(widget_router)
    app.include_router(conversations_router)
    return app
