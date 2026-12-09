"""The server-sent events of one chat turn (ARCHITECTURE.md Section 8): a union discriminated on
`type`. `parse_event` reads one back from its JSON-decoded dict."""

import re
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


# A figure the answer checks could not verify, even after the repair round, stays in the answer,
# wrapped in these tags: "It is <unverified>$34.00</unverified> (2020 listing)." (F51.)
#
# Why inline tags, not spans on an event: the flag has to travel wherever the text travels, and
# the text is already the one thing every path carries whole: the answer's deltas joined (the web,
# `make ask`), the recordings `web/scripts/record_demos.py` saves and the replays that play them,
# the history the client sends back, the trace. Offsets on an event would break as soon as
# anything rewrites the text, and Python counts code points where JavaScript counts UTF-16 units.
# The tags are inline HTML, so Markdown parses them as nodes of their own: the web pairs them into
# the flagged figure before it renders (any other renderer that skips HTML shows the figure plain).
# The model never writes them (`parse_answer` strips any) and never reads them: `ChatMessage`
# strips them from the history the client sends back.
UNVERIFIED_OPEN = "<unverified>"
UNVERIFIED_CLOSE = "</unverified>"
# A figure never holds "<", so the inside of a pair stops at the first one: linear, even on text
# with many opening tags and no closing ones.
_UNVERIFIED_PAIR = re.compile(r"<unverified>([^<]*)</unverified>")
# Any spelling of either tag (case, spaces, a self-closing slash, attributes): what stripping
# removes. It runs on every message a client sends, before any limit, so it must stay linear: no
# two quantifiers can claim the same characters (the whitespace runs are split by a required "/",
# and the attributes stop at the first "<" or ">"), so a long run with no tag fails in one pass.
_UNVERIFIED_TAG = re.compile(r"<\s*(?:/\s*)?unverified(?:[\s/][^<>]*)?>", re.IGNORECASE)


def strip_unverified_marks(text: str) -> str:
    """`text` with every unverified-figure tag removed and the figures kept."""
    return _UNVERIFIED_TAG.sub("", text)


def split_unverified(text: str) -> list[tuple[str, bool]]:
    """`text` as its pieces in order, each with whether it is a flagged figure (the inside of one
    `<unverified>…</unverified>` pair). A stray tag is dropped; empty pieces are left out."""
    pieces: list[tuple[str, bool]] = []
    at = 0
    for pair in _UNVERIFIED_PAIR.finditer(text):
        pieces += [(strip_unverified_marks(text[at : pair.start()]), False), (pair[1], True)]
        at = pair.end()
    pieces.append((strip_unverified_marks(text[at:]), False))
    return [(piece, flagged) for piece, flagged in pieces if piece]


class TextEvent(BaseModel):
    """A piece of the answer text: Markdown, with each figure the checks could not verify wrapped
    in `UNVERIFIED_OPEN` and `UNVERIFIED_CLOSE`."""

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
