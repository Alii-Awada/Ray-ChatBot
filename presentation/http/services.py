"""What the HTTP layer needs from the composition root.

The presentation layer depends on this protocol, not on ``app.bootstrap``, so it never
sees infrastructure types; ``app.bootstrap.AppServices`` satisfies it.
"""

from __future__ import annotations

from typing import Protocol

from application.conversation.ports import ConversationDeps
from application.conversation.sessions import StartSession
from application.shared.health import CheckReadiness
from application.tenancy.rate_limit import ThrottleRequests
from application.tenancy.sessions import AuthenticateSession
from application.tenancy.tenant_registry import TenantRegistry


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
