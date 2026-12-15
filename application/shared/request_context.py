"""Per-request context (request id, tenant id), read by logging and set by the delivery layer.

Context variables, so every log line written while handling a request carries them.
"""

from __future__ import annotations

from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
tenant_id_var: ContextVar[str] = ContextVar("tenant_id", default="-")


def begin_request(request_id: str) -> None:
    request_id_var.set(request_id)
    tenant_id_var.set("-")


def bind_tenant(tenant_id: str) -> None:
    tenant_id_var.set(tenant_id)


def current_request_id() -> str:
    return request_id_var.get()
