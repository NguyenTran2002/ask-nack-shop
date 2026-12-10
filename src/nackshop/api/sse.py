"""The server-sent-event wire format of a chat turn, and the shopper-facing error texts."""

import json

from fastapi.sse import ServerSentEvent, format_sse_event

from nackshop.agent.loop import INTERNAL_ERROR, PARTNER_LIMIT_TEXT
from nackshop.api.guards import Period
from nackshop.contracts.events import ErrorCode, ErrorEvent, Event, parse_event

ERROR_TEXT: dict[ErrorCode, str] = {
    "internal": INTERNAL_ERROR,
    "bad_request": "That request wasn't valid. Please reload the page and try again.",
    "bad_state": "This conversation can't be continued. Please start a new conversation.",
    "bad_photo": (
        "That photo couldn't be used. Please send a JPEG, PNG or WebP image under 5 MB and at "
        "most 4,096 px on a side."
    ),
    "too_long": "That message is too long. Please shorten it and try again.",
    "photo_too_large": "That photo is too large. Please send one under 5 MB.",
    "rate_limited": "Too many questions in a short time. Please wait a few minutes.",
    "budget_exhausted": "Today's demo budget is used up. Please try again tomorrow.",
    "partner_limit": PARTNER_LIMIT_TEXT,
    "unavailable": "The store assistant is unavailable right now. Please try again shortly.",
    "not_found": "That product isn't in the store.",
}
BUDGET_TEXT: dict[Period, str] = {
    "day": ERROR_TEXT["budget_exhausted"],
    "week": "This week's demo budget is used up. Please try again on Monday.",
    "month": "This month's demo budget is used up. Please try again next month.",
}


def to_sse(event: Event) -> ServerSentEvent:
    """One server-sent event per chat event: `event: <type>` and `data: <event JSON>`."""
    return ServerSentEvent(event=event.type, raw_data=event.model_dump_json())


def error_body(code: ErrorCode, message: str) -> bytes:
    """The body of a refused request: one `error` event in wire format."""
    event = ErrorEvent(code=code, message=message)
    return format_sse_event(event=event.type, data_str=event.model_dump_json())


def parse_sse(body: str) -> list[Event]:
    """The events of a wire-format body; comments (keep-alive pings) are ignored."""
    events: list[Event] = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        lines = block.split("\n")
        data = [line[5:].removeprefix(" ") for line in lines if line.startswith("data:")]
        if data:
            events.append(parse_event(json.loads("\n".join(data))))
    return events
