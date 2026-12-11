"""`POST /api/partners` through the FastAPI app (ARCHITECTURE.md 7.4 and Section 9): the shopper's
press is the only way partners turn on. It returns the report inside the signed state, then NACK's
short follow-up; the next `/api/chat` turn with that state offers `ask_partners`. `Api.partners`
ends every request with the Partners press, as the web client does."""

import base64

from nackshop.agent.intake import STOPPED_TEXT
from nackshop.agent.loop import PARTNER_LIMIT_TEXT, PHOTO_ONLY_QUESTION
from nackshop.agent.state import ConversationState
from nackshop.api.app import PARTNERS_UNAVAILABLE_TEXT
from nackshop.api.sse import parse_sse
from nackshop.contracts.events import DoneEvent, StoppedEvent
from nackshop.testing.fixtures import fixture_image
from nackshop.testing.llm import ScriptedReply
from nackshop.testing.services import (
    FakeFirstReader,
    fake_partner_search,
    make_kit,
    make_settings,
)
from tests.acceptance.api.conftest import msgs, refused, state_of, types

QUESTION = "Do you have Triple Eight helmets?"
ANSWER = "We carry three Triple Eight helmets."
# The partner follow-up's reply, scripted before any later `/api/chat` turn's.
FOLLOW_UP = ScriptedReply(content="Partner merchants have a few of these today.")
PRESSED = {"role": "user", "content": "", "kind": "partners"}


def tool_names(request: dict) -> set[str]:
    return {tool["function"]["name"] for tool in request["tools"]}


def of(events, kind: str) -> list:
    return [e for e in events if e.type == kind]


def test_partners_click_then_chat_offers_ask_partners(serve):
    search = fake_partner_search()
    kit = make_kit([FOLLOW_UP, ScriptedReply(content=ANSWER)], partner_search=search)
    api = serve(kit)
    resp = api.partners(QUESTION)
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(resp.text)
    assert types(events) == ["step", "partner_report", "text", "state", "done"]
    assert of(events, "text")[0].delta == FOLLOW_UP.content
    [token] = [e.state for e in of(events, "state")]
    state = kit.services.signer.verify_state(token, max_bytes=10**6)
    assert state.partners_on and state.partners_on_at == 2
    [report] = of(events, "partner_report")
    assert [r.report for r in state.partner_reports] == [report.report.report]
    [call] = search.calls
    assert call["question"] == QUESTION and call["image"] is None

    chat = api.chat(QUESTION, "Here is what partners have.", "Any in red?", state=token)
    assert types(parse_sse(chat.text))[-2:] == ["state", "done"]
    assert "ask_partners" in tool_names(kit.llm.requests[-1])
    still = kit.services.signer.verify_state(state_of(chat), max_bytes=10**6)
    assert still.partners_on and still.partner_reports == state.partner_reports


def test_partners_trace_records_the_report_by_its_ids(serve):
    api = serve(make_kit([FOLLOW_UP], partner_search=fake_partner_search()))
    events = parse_sse(api.partners(QUESTION).text)
    [report] = of(events, "partner_report")
    [token] = [e.state for e in of(events, "state")]
    [done] = of(events, "done")
    [doc] = api.traces.docs
    assert doc["_id"] == done.trace_id and doc["kind"] == "partners" and doc["error"] is False
    ids = [record.partner_id for record in report.report.report.records]
    assert {"type": "partner_report", "partner_ids": ids, "count": len(ids)} in doc["events"]
    assert {"type": "state", "bytes": len(token)} in doc["events"]
    assert token not in str(doc) and report.report.signature not in str(doc)
    assert doc["partners_on"] is False  # as the request's state had it
    assert {"type": "turn", "kind": "partners"} in doc["steps"]  # the follow-up's own record


def test_partners_unavailable_without_the_subagent(serve):
    api = serve(make_kit())
    event = refused(api.partners(QUESTION), 503, "unavailable")
    assert event.message == PARTNERS_UNAVAILABLE_TEXT
    assert event.message.startswith("Partner search is unavailable right now.")

    kit = make_kit(partner_search=fake_partner_search())
    kit.services.partner_catalog = None
    refused(serve(kit).partners(QUESTION), 503, "unavailable")
    assert kit.services.partner_search.calls == []


def test_partner_run_cap(serve):
    search = fake_partner_search()
    kit = make_kit([FOLLOW_UP], settings=make_settings(max_partner_runs=1), partner_search=search)
    api = serve(kit)
    token = state_of(api.partners(QUESTION))
    event = refused(
        api.partners(QUESTION, ANSWER, "Any in red?", state=token),
        429,
        "partner_limit",
    )
    assert event.message == PARTNER_LIMIT_TEXT
    assert len(search.calls) == 1  # the refused click ran no search


def test_partners_needs_the_pressed_turn_last(serve):
    search = fake_partner_search()
    api = serve(make_kit(partner_search=search))
    after_answer = {"messages": msgs(QUESTION, ANSWER)}  # the core's shape: now refused
    refused(api.client.post("/api/partners", json=after_answer), 400, "bad_request")
    answered = {"role": "assistant", "content": ANSWER}
    press_then_answer = {"messages": [*msgs(QUESTION), PRESSED, answered]}
    refused(api.client.post("/api/partners", json=press_then_answer), 400, "bad_request")
    checkout = {"messages": [*msgs(QUESTION), {"role": "user", "content": "", "kind": "checkout"}]}
    refused(api.client.post("/api/partners", json=checkout), 400, "bad_request")
    assert search.calls == []


def test_partners_needs_a_shopper_message(serve):
    api = serve(make_kit(partner_search=fake_partner_search()))
    only_answer = api.client.post(
        "/api/partners", json={"messages": [{"role": "assistant", "content": ANSWER}]}
    )
    refused(only_answer, 400, "bad_request")
    refused(api.partners("   ", ANSWER), 400, "bad_request")  # blank, no photo


def test_partners_without_a_question_or_photo_is_refused(serve):
    search = fake_partner_search()
    api = serve(make_kit(partner_search=search))
    only_the_press = {"messages": [PRESSED]}
    refused(api.client.post("/api/partners", json=only_the_press), 400, "bad_request")
    # An earlier question doesn't count: the latest typed message is blank, with no photo.
    refused(api.partners(QUESTION, ANSWER, ""), 400, "bad_request")
    assert search.calls == []


def test_partners_press_with_a_photo_and_no_text_is_accepted(serve):
    search = fake_partner_search()
    api = serve(make_kit([FOLLOW_UP], partner_search=search))
    photo = base64.b64encode(fixture_image("project-2020", "B01MYTOKV8")).decode()
    resp = api.client.post("/api/partners", json={"messages": [PRESSED], "photo": photo})
    assert resp.status_code == 200
    assert types(parse_sse(resp.text))[-2:] == ["state", "done"]
    [call] = search.calls
    assert call["image"][:2] == b"\xff\xd8" and call["question"] == PHOTO_ONLY_QUESTION
    assert call["history"] == []


def test_partners_too_long_counts_the_last_shopper_message(serve):
    settings = make_settings(max_message_chars=20)
    api = serve(make_kit(settings=settings, partner_search=fake_partner_search()))
    refused(api.partners("x" * 21, "ok"), 413, "too_long")


def test_partners_passes_the_normalized_photo(serve):
    search = fake_partner_search()
    api = serve(make_kit([FOLLOW_UP], partner_search=search))
    photo = base64.b64encode(fixture_image("project-2020", "B01MYTOKV8")).decode()
    resp = api.partners("", photo=photo)
    assert types(parse_sse(resp.text))[-2:] == ["state", "done"]
    [call] = search.calls
    assert call["image"][:2] == b"\xff\xd8"  # the normalized JPEG, never the base64 text
    assert api.traces.docs[0]["photo"]["width"] == 64


def test_partners_rejects_a_tampered_state(serve):
    api = serve(make_kit([FOLLOW_UP], partner_search=fake_partner_search()))
    token = state_of(api.partners(QUESTION))
    bad = token[:-1] + ("A" if token[-1] != "A" else "B")
    refused(api.partners(QUESTION, ANSWER, "More?", state=bad), 400, "bad_state")


def test_locked_state_partners_refused(serve):
    search = fake_partner_search()
    kit = make_kit([], partner_search=search)  # any model call fails the turn
    reader = FakeFirstReader()  # a first read fails the test
    kit.services.first_reader = reader
    api = serve(kit)
    token = kit.services.signer.sign_state(ConversationState(locked=True))
    resp = api.partners(QUESTION, ANSWER, state=token)
    assert resp.status_code == 200
    [doc] = api.traces.docs
    assert parse_sse(resp.text) == [
        StoppedEvent(message=STOPPED_TEXT),
        DoneEvent(cost_usd=0, trace_id=doc["_id"]),
    ]
    assert search.calls == [] and reader.calls == [] and kit.llm.requests == []
    assert doc["kind"] == "partners" and doc["steps"] == [] and doc["cost_usd"] == 0
