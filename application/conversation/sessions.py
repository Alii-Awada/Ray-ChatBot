"""StartSession: a widget opens a session for a new anonymous visitor.

Two steps, so the caller can apply per-tenant admission control (rate limiting) between
them: ``admit`` resolves the tenant from the public widget key and the page origin (never
from the request body); ``execute`` mints the visitor, opens their first conversation and
signs a session token bound to that origin.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from application.conversation.commands import CreateConversation
from application.conversation.errors import translates_domain_errors
from application.conversation.ports import ConversationDeps
from application.shared.request_context import bind_tenant
from application.tenancy.rate_limit import ClientAddress, ThrottleRequests
from application.tenancy.sessions import SessionForbidden
from application.tenancy.tenant_registry import TenantRegistry, TenantResolutionError
from domain.conversation.values import User
from domain.tenancy.manifest import TenantManifest, normalize_origin
from domain.tenancy.session import SessionClaims, SessionTokenService


class FixedUser:
    """``CurrentUserService`` that always returns one known user."""

    def __init__(self, user: User) -> None:
        self._user = user

    def current(self) -> User:
        return self._user

    @classmethod
    def visitor(cls, tenant_id: str, user_id: uuid.UUID) -> FixedUser:
        """The anonymous widget visitor ``user_id`` of ``tenant_id``."""
        return cls(User(id=user_id, tenant_id=tenant_id))


@dataclass(frozen=True)
class SessionStarted:
    token: str
    expires_in: int
    conversation_id: uuid.UUID
    user: User
    manifest: TenantManifest


@dataclass(frozen=True)
class AdmittedWidget:
    manifest: TenantManifest
    origin: str


class StartSession:
    """Admit a widget (key + origin), rate-limit the client, then start a visitor session."""

    def __init__(
        self,
        deps: ConversationDeps,
        tenants: TenantRegistry,
        tokens: SessionTokenService,
        throttle: ThrottleRequests,
    ) -> None:
        self._deps, self._tenants, self._tokens = deps, tenants, tokens
        self._throttle = throttle

    def admit(self, widget_key: str, origin: str | None) -> AdmittedWidget:
        norm = normalize_origin(origin)
        try:
            manifest = self._tenants.resolve(widget_key, norm)
        except TenantResolutionError as exc:
            raise SessionForbidden("widget not allowed on this origin") from exc
        assert norm is not None  # resolve() rejects a missing origin
        return AdmittedWidget(manifest, norm)

    async def execute(
        self, widget_key: str, origin: str | None, client: ClientAddress
    ) -> SessionStarted:
        """Raises ``SessionForbidden`` (403) or ``RateLimited`` (429); nothing is created then."""
        admitted = self.admit(widget_key, origin)
        bind_tenant(admitted.manifest.tenant_id)
        self._throttle.check("session", admitted.manifest.tenant_id, client)
        return await self._start(admitted)

    @translates_domain_errors
    async def _start(self, admitted: AdmittedWidget) -> SessionStarted:
        manifest = admitted.manifest
        user = User(id=uuid.uuid4(), tenant_id=manifest.tenant_id)
        conversation = await CreateConversation(self._deps, FixedUser(user)).execute()
        token = self._tokens.issue(
            SessionClaims(
                tenant_id=manifest.tenant_id,
                conversation_id=conversation.id,
                origin=admitted.origin,
                manifest_version=manifest.version,
                user_id=user.id,
            )
        )
        return SessionStarted(token, self._tokens.ttl_s, conversation.id, user, manifest)
