"""Widget API: /v1/session, /v1/chat (SSE), /v1/feedback, and health probes.

Thin controllers: they authenticate, rate-limit and translate; every workflow is an
application use case.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from presentation.http.dependencies import (
    SendMessageUC,
    Session,
    SubmitFeedbackUC,
    Svc,
    client_of,
    enforce_rate_limit,
)
from presentation.http.schemas import (
    ChatRequest,
    FeedbackRequest,
    SessionRequest,
    SessionResponse,
)
from presentation.http.sse import reply_stream

router = APIRouter()


@router.get("/healthz", include_in_schema=False)
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz", include_in_schema=False)
async def readyz(svc: Svc) -> dict[str, Any]:
    checks = await svc.readiness.execute()
    if not all(checks.values()):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, checks)
    return checks


@router.post("/v1/session", response_model=SessionResponse, tags=["widget"])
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


@router.post("/v1/chat", tags=["widget"])
async def chat(
    body: ChatRequest, request: Request, svc: Svc, claims: Session, send: SendMessageUC
) -> StreamingResponse:
    """Send a message to the session's conversation; the reply streams as SSE."""
    enforce_rate_limit(request, svc, "chat", claims.tenant_id)
    pending = await send.execute(claims.conversation_id, body.message, order=body.order)
    return reply_stream(pending)


@router.post("/v1/feedback", status_code=status.HTTP_204_NO_CONTENT, tags=["widget"])
async def feedback(body: FeedbackRequest, claims: Session, submit: SubmitFeedbackUC) -> None:
    """Rate an assistant reply: in the session's conversation unless ``conversation_id`` is set."""
    conversation_id = body.conversation_id or claims.conversation_id
    await submit.execute(conversation_id, body.message_id, body.rating, body.comment)
