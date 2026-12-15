"""The skill contract from the blueprint, plus a citation placeholder convention.

Citations: a skill cannot know how many sources other skills already returned in the
same turn, so it marks sources in ``content`` with ``cite(i)`` (``{{cite:i}}``), where
``i`` indexes ``SkillResult.citations``. The orchestrator replaces each placeholder
with a turn-global number such as ``[3]`` and keeps the mapping, so citations the model
invents can be dropped server-side.

Offers: a skill may also return ``products`` the visitor can add to the website's own
cart. They are data for the widget (an "Add to order" card), not actions: nothing changes
until the visitor clicks, and then only in the visitor's browser.

Order snapshot: the website keeps the cart and placed orders in the visitor's browser; the
widget can send what the site shares with each message (``OrderSnapshot``). It is the
visitor's own, unverified data, read by skills through ``SkillContext.order``.

The skill contract (read-only, schema-validated, citable).
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any, ClassVar, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

# ---- contract ----------------------------------------------------------------------------------
CITE_PLACEHOLDER = re.compile(r"\{\{cite:(\d+)\}\}")


def cite(index: int) -> str:
    """Placeholder for ``SkillResult.citations[index]`` inside skill content."""
    return f"{{{{cite:{index}}}}}"


class _Shared(BaseModel):
    # Fields the site sends beyond these (name, phone, address...) are dropped on purpose.
    model_config = ConfigDict(frozen=True, extra="ignore")


class CartLine(_Shared):
    """One product line of the visitor's cart or of a placed order."""

    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    price: Decimal = Field(ge=0, le=100_000, decimal_places=2)  # unit price, as the site shows
    qty: int = Field(ge=1, le=999)


class PlacedOrder(_Shared):
    """An order the visitor placed on the website, as their browser remembers it."""

    number: str = Field(min_length=1, max_length=32)
    placed_at: str | None = Field(default=None, max_length=40)  # ISO 8601
    mode: str | None = Field(default=None, max_length=20)  # e.g. pickup, delivery
    when: str | None = Field(default=None, max_length=40)  # "asap" or an ISO time
    status: str | None = Field(default=None, max_length=40)  # e.g. Preparing, Cancelled
    cancellable: bool | None = None
    items: list[CartLine] = Field(default_factory=list, max_length=50)
    total: Decimal | None = Field(default=None, ge=0, le=1_000_000, decimal_places=2)


class OrderSnapshot(_Shared):
    """The cart and recent orders the website shared from the visitor's browser."""

    cart: list[CartLine] = Field(default_factory=list, max_length=50)
    orders: list[PlacedOrder] = Field(default_factory=list, max_length=10)

    @classmethod
    def parse(cls, raw: object) -> OrderSnapshot | None:
        """The snapshot, or None when none was sent or it is malformed (never an error:
        a broken cart on the site must not break the chat)."""
        if raw is None:
            return None
        try:
            return cls.model_validate(raw)
        except ValidationError:
            return None


class SkillContext(BaseModel):
    model_config = ConfigDict(frozen=True)

    tenant_id: str
    user_id: str | None = None  # None = anonymous visitor
    scopes: list[str] = Field(default_factory=list)  # from the host-signed JWT
    locale: str = "en"
    config: dict[str, Any] = Field(default_factory=dict)  # this skill's manifest block
    order: OrderSnapshot | None = None  # shared by the website for this message, if any


class Citation(BaseModel):
    model_config = ConfigDict(frozen=True)

    title: str
    url: str


class ProductOffer(BaseModel):
    """A product the widget shows with an "Add to order" button (price from the site)."""

    model_config = ConfigDict(frozen=True)

    sku: str
    name: str
    price: str  # decimal string, e.g. "13.50"
    url: str  # the page that lists it


class SkillResult(BaseModel):
    content: str  # text handed to the LLM
    citations: list[Citation] = Field(default_factory=list)  # shown to the user
    products: list[ProductOffer] = Field(default_factory=list)  # shown as an order card
    sensitive: bool = False  # True = never cache, never log raw


@runtime_checkable
class Skill(Protocol):
    name: ClassVar[str]
    description: ClassVar[str]
    input_schema: ClassVar[type[BaseModel]]
    requires_auth: ClassVar[bool]
    required_scopes: ClassVar[list[str]]
    side_effects: ClassVar[bool]

    async def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult: ...
