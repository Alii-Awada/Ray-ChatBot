"""HTTP middleware: per-request context (request id), per-tenant CORS, and a JSON 500.

An unhandled exception becomes ``{"detail": "internal error", "code": "internal"}`` here,
not in a Starlette handler: those run outside this middleware, so the response would lose
its ``X-Request-ID`` (the id to look the traceback up with) and its CORS headers.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse

from application.shared.request_context import begin_request, current_request_id
from presentation.http.services import HttpServices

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
