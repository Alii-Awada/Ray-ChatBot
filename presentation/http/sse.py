"""Server-Sent Events: maps ``SendMessage`` events to the stream the widget reads.

Events: ``status`` {tool}, ``token`` {text}, ``products`` {items: [{sku, name, price,
url}], checkout_url} (products the visitor can add to the site's cart with one click), then
``final`` {message_id, text, citations, grounded} or ``error`` {message}.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi.responses import StreamingResponse

from application.conversation.send_message import (
    PendingReply,
    ProductSuggestions,
    ReplyCompleted,
    ReplyDelta,
    ReplyFailed,
    ToolActivity,
)

_ERRORS = {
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
                {"message": _ERRORS[event.reason], "user_message_id": str(event.user_message_id)},
            )


def reply_stream(pending: PendingReply) -> StreamingResponse:
    return StreamingResponse(
        _frames(pending),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
