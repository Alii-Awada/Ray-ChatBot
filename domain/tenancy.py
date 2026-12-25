"""Tenant manifest: the aggregate that configures one customer.

Sections:

- manifest: Pydantic models for the versioned tenant manifest (see blueprint, "Tenant
  configuration").
- session: Widget sessions: what a session token asserts, and the port that signs and checks it.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

# ---- manifest ----------------------------------------------------------------------------------
_TENANT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_LINK_KEY_RE = re.compile(r"^[a-z0-9_ -]{1,64}$")


def normalize_origin(origin: str | None) -> str | None:
    """The form origins are compared in: trimmed, no trailing slash, lower case.

    ``None`` for a missing or empty origin. Configured ``allowed_origins`` are stored in the
    same form, so an ``Origin`` header matches its manifest entry exactly.
    """
    if not origin:
        return None
    return origin.strip().rstrip("/").lower() or None


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


class _Strict(BaseModel):
    """Base: unknown keys are an error, so a typo never silently disables a setting."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Branding(_Strict):
    bot_name: str = Field(default="Assistant", min_length=1, max_length=60)
    primary_color: str = "#0B5FFF"
    position: Literal["bottom-right", "bottom-left"] = "bottom-right"
    greeting: str = Field(default="Hi! How can I help?", max_length=300)
    # Optional theme, so the widget can match the site: accent (launcher, order buttons and
    # the header underline), header background and panel surface default to the primary
    # colour and white; heading_font picks a font family, never a free CSS value.
    accent_color: str | None = None
    header_color: str | None = None
    surface_color: str | None = None
    heading_font: Literal["system", "serif"] = "system"
    corner_radius: int = Field(default=12, ge=0, le=24)

    @field_validator("primary_color", "accent_color", "header_color", "surface_color")
    @classmethod
    def _hex(cls, v: str | None) -> str | None:
        if v is not None and not _HEX_COLOR_RE.match(v):
            raise ValueError("colors must be #RRGGBB hex values")
        return v


class ModelConfig(_Strict):
    tier: Literal["small", "standard", "large"] = "standard"
    max_output_tokens: int = Field(default=600, ge=64, le=4096)
    temperature: float = Field(default=0.2, ge=0.0, le=1.5)


class Persona(_Strict):
    tone: str = Field(default="friendly, concise", max_length=200)
    languages: list[str] = Field(default_factory=lambda: ["en"], min_length=1)
    refuse_topics: list[str] = Field(default_factory=list)
    # What the bot is for. With strict_scope (the default) it declines everything else
    # (coding, homework, general knowledge, writing tasks...), in the prompt and in code.
    scope: list[str] = Field(
        default_factory=lambda: [
            "the products sold on this website (features, prices, availability)",
            "the store's policies (shipping, delivery, returns, refunds, warranty, payment)",
            "orders (how to order, order status, changes and cancellations)",
            "contacting the store's support",
        ],
        min_length=1,
    )
    strict_scope: bool = True
    # Reply used when a request is out of scope, per language code. Missing languages
    # fall back to the built-in English/French text.
    off_topic_reply: dict[str, str] = Field(default_factory=dict)

    @field_validator("languages")
    @classmethod
    def _lang_codes(cls, v: list[str]) -> list[str]:
        for code in v:
            if not re.fullmatch(r"[a-z]{2}(-[A-Z]{2})?", code):
                raise ValueError(f"invalid language code: {code!r}")
        return v


class AuthConfig(_Strict):
    jwt_issuer: AnyHttpUrl
    jwks_url: AnyHttpUrl


class SiteSource(_Strict):
    type: Literal["sitemap", "urls", "upload"]
    url: AnyHttpUrl | None = None
    urls: list[AnyHttpUrl] = Field(default_factory=list)
    recrawl: Literal["hourly", "daily", "weekly", "manual"] = "daily"
    include: list[str] = Field(default_factory=list, description="regexes a URL must match")
    exclude: list[str] = Field(default_factory=list, description="regexes that drop a URL")
    public_url: AnyHttpUrl | None = Field(
        default=None,
        description="address visitors open the crawled pages at, when it differs from the crawl "
        "address (e.g. a dev tunnel); citations and product links are shown under it",
    )

    def crawl_origins(self) -> set[str]:
        """Origins this source crawls (``scheme://host[:port]``)."""
        urls = [self.url, *self.urls] if self.url is not None else list(self.urls)
        return {_origin(str(u)) for u in urls}

    @model_validator(mode="after")
    def _check_shape(self) -> SiteSource:
        if self.type == "sitemap" and self.url is None:
            raise ValueError("sitemap source requires 'url'")
        if self.type == "urls" and not self.urls:
            raise ValueError("urls source requires a non-empty 'urls' list")
        for pattern in (*self.include, *self.exclude):
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"invalid regex {pattern!r}: {exc}") from exc
        return self


class SiteSearchConfig(_Strict):
    enabled: bool = True
    sources: list[SiteSource] = Field(default_factory=list)
    top_k: int = Field(default=5, ge=1, le=20)
    min_similarity: float = Field(
        default=0.45,
        ge=0.0,
        le=1.0,
        description="cosine similarity of the best hit below which the bot says it doesn't know",
    )


class PageNavigatorConfig(_Strict):
    enabled: bool = True
    links: dict[str, AnyHttpUrl] = Field(default_factory=dict)

    @field_validator("links")
    @classmethod
    def _keys(cls, v: dict[str, AnyHttpUrl]) -> dict[str, AnyHttpUrl]:
        for key in v:
            if not _LINK_KEY_RE.match(key):
                raise ValueError(f"link key {key!r} must be lowercase words")
        return v


class AccountLookupConfig(_Strict):
    enabled: bool = False
    provider_base_url: AnyHttpUrl | None = None
    endpoints: list[Literal["profile", "orders", "subscriptions"]] = Field(default_factory=list)
    credential_secret_name: str | None = Field(
        default=None, description="name of the secret in the secret manager; never the secret"
    )

    @model_validator(mode="after")
    def _check(self) -> AccountLookupConfig:
        if self.enabled and self.provider_base_url is None:
            raise ValueError("account_lookup.enabled requires provider_base_url")
        return self


class HandoffChannels(_Strict):
    email: EmailStr | None = None
    url: AnyHttpUrl | None = None
    ticket_url: AnyHttpUrl | None = None


class HandoffConfig(_Strict):
    enabled: bool = True
    channels: HandoffChannels = Field(default_factory=HandoffChannels)


class SuggestItemsConfig(_Strict):
    """Product suggestions with an "Add to order" card; the site's own cart and checkout."""

    enabled: bool = False
    checkout_url: AnyHttpUrl | None = Field(
        default=None, description="the site's order page the widget's Checkout button opens"
    )
    max_items: int = Field(default=5, ge=1, le=10)

    @model_validator(mode="after")
    def _check(self) -> SuggestItemsConfig:
        if self.enabled and self.checkout_url is None:
            raise ValueError("suggest_items.enabled requires checkout_url")
        return self


class ViewOrderConfig(_Strict):
    """Read the cart and recent orders the website shares from the visitor's browser."""

    enabled: bool = False
    cart_url: AnyHttpUrl | None = Field(
        default=None, description="the site's cart/order page, cited for the cart"
    )
    track_url: AnyHttpUrl | None = Field(
        default=None, description="the site's order tracking page; ?n=<order number> is added"
    )

    @model_validator(mode="after")
    def _check(self) -> ViewOrderConfig:
        if self.enabled and self.cart_url is None:
            raise ValueError("view_order.enabled requires cart_url")
        return self


class SkillsConfig(_Strict):
    site_search: SiteSearchConfig = Field(default_factory=SiteSearchConfig)
    page_navigator: PageNavigatorConfig = Field(default_factory=PageNavigatorConfig)
    account_lookup: AccountLookupConfig = Field(default_factory=AccountLookupConfig)
    suggest_items: SuggestItemsConfig = Field(default_factory=SuggestItemsConfig)
    view_order: ViewOrderConfig = Field(default_factory=ViewOrderConfig)
    handoff: HandoffConfig = Field(default_factory=HandoffConfig)

    def enabled_names(self) -> list[str]:
        """The enabled skills, in declaration order (the order tools are offered in)."""
        return [name for name in type(self).model_fields if getattr(self, name).enabled]

    def block(self, name: str) -> dict[str, Any]:
        """A skill's configuration as JSON (its ``SkillContext.config``); ``{}`` if unknown."""
        if name not in type(self).model_fields:
            return {}
        config: dict[str, Any] = getattr(self, name).model_dump(mode="json")
        return config


class Limits(_Strict):
    requests_per_minute_per_ip: int = Field(default=20, ge=1, le=10_000)
    monthly_message_quota: int = Field(default=50_000, ge=1)


class TenantManifest(_Strict):
    tenant_id: str
    version: int = Field(ge=1)
    widget_key: str = Field(
        min_length=16,
        max_length=128,
        description="public, non-secret key embedded in the script tag; bound to allowed_origins",
    )
    allowed_origins: list[str] = Field(min_length=1)
    branding: Branding = Field(default_factory=Branding)
    model: ModelConfig = Field(default_factory=ModelConfig)
    persona: Persona = Field(default_factory=Persona)
    auth: AuthConfig | None = None
    skills: SkillsConfig = Field(default_factory=SkillsConfig)
    limits: Limits = Field(default_factory=Limits)

    @field_validator("tenant_id")
    @classmethod
    def _tenant_id(cls, v: str) -> str:
        if not _TENANT_ID_RE.match(v):
            raise ValueError("tenant_id must be lowercase letters, digits and hyphens")
        return v

    @field_validator("allowed_origins")
    @classmethod
    def _origins(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for origin in v:
            parts = urlsplit(origin)
            if parts.scheme not in {"https", "http"} or not parts.netloc:
                raise ValueError(f"origin {origin!r} must be scheme://host[:port]")
            if parts.path not in {"", "/"} or parts.query or parts.fragment:
                raise ValueError(f"origin {origin!r} must not contain a path")
            normalized = f"{parts.scheme}://{parts.netloc}".lower()  # == normalize_origin(origin)
            if normalized not in out:  # e.g. ${BASE_URL} left at its localhost default
                out.append(normalized)
        return out

    @model_validator(mode="after")
    def _cross_checks(self) -> TenantManifest:
        if self.skills.account_lookup.enabled and self.auth is None:
            raise ValueError("account_lookup requires an 'auth' block (jwt_issuer, jwks_url)")
        for src in self.skills.site_search.sources:
            if (
                src.public_url is not None
                and _origin(str(src.public_url)) not in self.allowed_origins
            ):
                raise ValueError("site_search public_url must be one of allowed_origins")
        return self

    def public_url(self, url: str) -> str:
        """``url`` as visitors open it: a page crawled at a source's address is moved to that
        source's ``public_url``; anything else is returned unchanged."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}".lower()
        for src in self.skills.site_search.sources:
            if src.public_url is not None and origin in src.crawl_origins():
                public = _origin(str(src.public_url))
                return public + url[len(origin) :]
        return url

    def allowed_hosts(self) -> set[str]:
        """Hosts the bot may link to: the tenant's origins plus every configured link host."""
        hosts = {urlsplit(o).hostname or "" for o in self.allowed_origins}
        for url in self.skills.page_navigator.links.values():
            hosts.add(url.host or "")
        channels = self.skills.handoff.channels
        view_order = self.skills.view_order
        for maybe in (
            channels.url,
            channels.ticket_url,
            self.skills.suggest_items.checkout_url,
            view_order.cart_url,
            view_order.track_url,
        ):
            if maybe is not None:
                hosts.add(maybe.host or "")
        for src in self.skills.site_search.sources:
            if src.url is not None:
                hosts.add(src.url.host or "")
            hosts.update(u.host or "" for u in src.urls)
        hosts.discard("")
        return {h.lower() for h in hosts}


# ---- session -----------------------------------------------------------------------------------
MIN_SECRET_CHARS = 48
"""Shortest accepted session-signing secret (HS256: 48 random characters is ~288 bits)."""


class SessionError(PermissionError):
    """A session token is missing, forged, expired or malformed."""


@dataclass(frozen=True)
class SessionClaims:
    tenant_id: str
    conversation_id: uuid.UUID
    origin: str
    manifest_version: int
    user_id: uuid.UUID  # the anonymous visitor who owns the session's conversations


class SessionTokenService(Protocol):
    """Issues and verifies signed session tokens (JWT in infrastructure)."""

    @property
    def ttl_s(self) -> int: ...

    def issue(self, claims: SessionClaims) -> str: ...

    def verify(self, token: str) -> SessionClaims:
        """Return the claims, or raise ``SessionError``."""
        ...
