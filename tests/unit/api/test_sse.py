import json
from datetime import UTC, datetime
from typing import get_args

from fastapi.sse import format_sse_event

from nackshop.agent.intake import STOPPED_TEXT
from nackshop.agent.loop import INTERNAL_ERROR, PARTNER_LIMIT_TEXT
from nackshop.api.sse import BUDGET_TEXT, ERROR_TEXT, error_body, parse_sse, to_sse
from nackshop.config import Settings
from nackshop.contracts.cards import ProductCard
from nackshop.contracts.cart import Cart
from nackshop.contracts.events import (
    CartEvent,
    CitationEvent,
    DoneEvent,
    ErrorCode,
    ErrorEvent,
    Event,
    PartnerReportEvent,
    StateEvent,
    StepEvent,
    StoppedEvent,
    SuggestPartnersEvent,
    TextEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from nackshop.contracts.partners import PartnerReport, SignedPartnerReport


def _every_event() -> list:
    report = PartnerReport(
        query_understood="a lamp",
        records=[],
        text="Nothing found.\nTry again.",
        created_at=datetime(2026, 12, 8, tzinfo=UTC),
        catalog_calls=1,
    )
    return [
        StepEvent(label="Searching the catalog"),
        ToolCallEvent(call_id="c1", name="search", arguments={"query": "lamp\nline two"}),
        ToolResultEvent(call_id="c1", name="search", summary="3 found", product_ids=["1604189274"]),
        TextEvent(delta="Two lines:\nhere, — with unicode and a \r carriage return"),
        CitationEvent(
            product_id="1604189274",
            catalog="project-2020",
            card=ProductCard(
                product_id="1604189274",
                source="project-2020",
                title="Learning cubes — set of 100",
                listed_year=2020,
            ),
        ),
        SuggestPartnersEvent(reason="Not in the store."),
        PartnerReportEvent(report=SignedPartnerReport(report=report, signature="sig")),
        CartEvent(cart=Cart()),
        StateEvent(state="abc.def"),
        DoneEvent(cost_usd=0.0031, trace_id="t1"),
        ErrorEvent(code="internal", message="oops"),
        StoppedEvent(message=STOPPED_TEXT),
    ]


def test_sse_round_trips_every_event_type():
    events = _every_event()
    union = get_args(get_args(Event)[0])
    assert {type(e) for e in events} == set(union)
    body = ""
    for event in events:
        sse = to_sse(event)
        assert sse.event == event.type
        body += format_sse_event(data_str=sse.raw_data, event=sse.event).decode()
    assert parse_sse(body) == events


def test_the_stopped_event_on_the_wire():
    # The web client reads exactly this shape (F97).
    sse = to_sse(StoppedEvent(message=STOPPED_TEXT))
    assert sse.event == "stopped"
    assert json.loads(sse.raw_data) == {"type": "stopped", "message": STOPPED_TEXT}


def test_parse_sse_ignores_comments_and_pings():
    body = ": ping\n\n" + error_body("bad_state", "x").decode() + ": ping\n\n"
    assert parse_sse(body) == [ErrorEvent(code="bad_state", message="x")]
    assert parse_sse("") == []


def test_error_body_is_one_error_event():
    body = error_body("rate_limited", "Slow down.")
    assert body.endswith(b"\n\n")
    assert parse_sse(body.decode()) == [ErrorEvent(code="rate_limited", message="Slow down.")]


def test_every_error_code_has_shopper_text():
    assert set(ERROR_TEXT) == set(get_args(ErrorCode))
    assert all(text.strip() for text in ERROR_TEXT.values())
    assert ERROR_TEXT["internal"] == INTERNAL_ERROR
    assert ERROR_TEXT["partner_limit"] == PARTNER_LIMIT_TEXT
    assert ERROR_TEXT["too_long"] == "That message is too long. Please shorten it and try again."
    assert ERROR_TEXT["rate_limited"] == (
        "Too many questions in a short time. Please wait a few minutes."
    )


def test_budget_text_covers_each_period():
    assert set(BUDGET_TEXT) == {"day", "week", "month"}
    assert BUDGET_TEXT["day"] == ERROR_TEXT["budget_exhausted"]
    assert BUDGET_TEXT["week"] == "This week's demo budget is used up. Please try again on Monday."
    assert BUDGET_TEXT["month"] == (
        "This month's demo budget is used up. Please try again next month."
    )


def test_photo_error_texts_state_the_configured_limits():
    settings = Settings()
    assert f"{settings.max_photo_bytes // 1_000_000} MB" in ERROR_TEXT["bad_photo"]
    assert f"{settings.max_photo_side_px:,} px" in ERROR_TEXT["bad_photo"]
    assert f"{settings.max_photo_bytes // 1_000_000} MB" in ERROR_TEXT["photo_too_large"]
