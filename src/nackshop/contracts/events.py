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
    "not_found",  # GET /api/products/{catalog}/{product_id}: no such product in that catalog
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
    """A tool call's result for the UI: a summary line and the product IDs it returned, plus a
    `cards` entry for each store product it returned with listing data (search hits,
    `get_products` listings, the listings `price_stats` kept), in `product_ids` order. An ID can
    have no card (a cart tool's line, a partner product: the partner report carries those). Each
    card is built by the same code as a `citation` event's card, so a product's card is the same
    wherever it appears. At most 50 cards (a search's largest `k`)."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["tool_result"] = "tool_result"
    call_id: str
    name: str
    summary: str
    product_ids: list[str]
    cards: list[ProductCard] = Field(default_factory=list)

    @model_validator(mode="after")
    def _cards_follow_the_ids(self) -> Self:
        ids = [card.product_id for card in self.cards]
        if any(card.source == "partner" for card in self.cards):
            raise ValueError("a tool result carries store products' cards only")
        if len(set(ids)) != len(ids) or not set(ids) <= set(self.product_ids):
            raise ValueError("each card is one of product_ids, once")
        order: dict[str, int] = {}  # each ID's first place, as `result_cards` orders them
        for index, product_id in enumerate(self.product_ids):
            order.setdefault(product_id, index)
        if [order[i] for i in ids] != sorted(order[i] for i in ids):
            raise ValueError("the cards are not in product_ids order")
        return self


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
    """The signed conversation state token, emitted once per successful turn, just before `done`.
    `record` is the turn's signed record (`nackshop.contracts.records`), when the turn ran tools
    and carrying is on: the client keeps it with this turn's answer and sends it back on that
    assistant message (`ChatMessage.record`). Older events parse to None."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["state"] = "state"
    state: str = Field(min_length=1)
    record: str | None = Field(default=None, min_length=1)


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


class StoppedEvent(BaseModel):
    """The conversation is stopped (F97): the last message tried to change how NACK works, or
    the request carried a stopped conversation's state. `message` is the fixed notice
    (`nackshop.agent.intake.STOPPED_TEXT`), never a model's words. The turn that stops sends this,
    the state signed with `locked` on, and `done`; the API answers any later request on that
    state with this and `done` alone. Nothing else runs."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["stopped"] = "stopped"
    message: str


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
    | ErrorEvent
    | StoppedEvent,
    Field(discriminator="type"),
]

_EVENT_ADAPTER: TypeAdapter[Event] = TypeAdapter(Event)


def parse_event(data: dict[str, Any]) -> Event:
    """One event from its dict (`model_dump()`, or `model_dump_json()` decoded)."""
    return _EVENT_ADAPTER.validate_python(data)
