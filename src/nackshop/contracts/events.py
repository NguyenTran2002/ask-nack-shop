"""The server-sent events of one chat turn (ARCHITECTURE.md Section 8): a union discriminated on
`type`. `parse_event` reads one back from its JSON-decoded dict."""

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from nackshop.contracts.cards import ProductCard
from nackshop.contracts.cart import Cart
from nackshop.contracts.partners import SignedPartnerReport
from nackshop.contracts.products import Catalog

ErrorCode = Literal[
    "internal",
    "bad_request",
    "bad_state",
    "bad_photo",
    "too_long",
    "photo_too_large",
    "rate_limited",
    "budget_exhausted",
    "partner_limit",
    "unavailable",
]


class StepEvent(BaseModel):
    """A progress line for the UI ("Searching the catalog")."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["step"] = "step"
    label: str


class ToolCallEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["tool_call"] = "tool_call"
    call_id: str
    name: str
    arguments: dict[str, Any]


class ToolResultEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["tool_result"] = "tool_result"
    call_id: str
    name: str
    summary: str
    product_ids: list[str]


class TextEvent(BaseModel):
    """A piece of the answer text."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["text"] = "text"
    delta: str


class CitationEvent(BaseModel):
    """A product the answer cites: a product ID from a catalog, or a partner product ID, with the
    product card code built for it from this turn's evidence (never from the model)."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["citation"] = "citation"
    product_id: str
    catalog: Catalog | Literal["partner"]
    card: ProductCard

    @model_validator(mode="after")
    def _card_is_this_products(self) -> Self:
        if self.card.product_id != self.product_id:
            raise ValueError("the card is another product's")
        if self.card.source != self.catalog:
            raise ValueError("the card's source is not the citation's catalog")
        return self


class SuggestPartnersEvent(BaseModel):
    """Partners off: the agent suggests the partner button."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["suggest_partners"] = "suggest_partners"
    reason: str


class PartnerReportEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["partner_report"] = "partner_report"
    report: SignedPartnerReport


class CartEvent(BaseModel):
    """The shopper's cart after a cart tool ran (the whole cart, so the UI just replaces it)."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["cart"] = "cart"
    cart: Cart


class StateEvent(BaseModel):
    """The signed conversation state token, emitted once per successful turn, just before `done`."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["state"] = "state"
    state: str = Field(min_length=1)


class DoneEvent(BaseModel):
    """The turn finished; what it cost."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["done"] = "done"
    cost_usd: float = Field(ge=0, allow_inf_nan=False)
    trace_id: str | None = None


class ErrorEvent(BaseModel):
    """The turn failed; a message safe to show the shopper, and a code the UI can act on."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["error"] = "error"
    message: str
    code: ErrorCode = "internal"


Event = Annotated[
    StepEvent
    | ToolCallEvent
    | ToolResultEvent
    | TextEvent
    | CitationEvent
    | SuggestPartnersEvent
    | PartnerReportEvent
    | CartEvent
    | StateEvent
    | DoneEvent
    | ErrorEvent,
    Field(discriminator="type"),
]

_EVENT_ADAPTER: TypeAdapter[Event] = TypeAdapter(Event)


def parse_event(data: dict[str, Any]) -> Event:
    """One event from its dict (`model_dump()`, or `model_dump_json()` decoded)."""
    return _EVENT_ADAPTER.validate_python(data)
