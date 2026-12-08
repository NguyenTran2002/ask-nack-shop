"""The partner button's turn (ARCHITECTURE.md 7.4): the shopper's click turns partners on, runs
one partner search for their last question, and returns the report inside the signed state."""

from nackshop.agent.loop import INTERNAL_ERROR, PARTNER_LIMIT_TEXT, run_partner_button
from nackshop.agent.prompts import EARLIER_PHOTO_TEXT
from nackshop.agent.state import ConversationState
from nackshop.contracts.chat import ChatMessage
from nackshop.testing.fixtures import fixture_image
from nackshop.testing.services import fake_partner_search, make_kit, make_settings

PHOTO_QUESTION = "Find products like the one in the shopper's photo."


def msgs(*texts: str) -> list[ChatMessage]:
    """Alternating user and assistant messages, the user's first."""
    return [
        ChatMessage(role="user" if i % 2 == 0 else "assistant", content=text)
        for i, text in enumerate(texts)
    ]


def press(kit, *texts, state=None, photo=None, trace=None) -> list:
    return list(
        run_partner_button(
            msgs(*texts),
            state=state or ConversationState(),
            photo=photo,
            services=kit.services,
            settings=kit.settings,
            trace=trace,
        )
    )


def types(events) -> list[str]:
    return [e.type for e in events]


def test_button_turns_partners_on_and_reports():
    search = fake_partner_search()
    kit = make_kit(partner_search=search)
    start = ConversationState()
    events = press(kit, "  Do you have Triple Eight helmets?  ", state=start)
    assert types(events) == ["step", "partner_report", "state", "done"]
    assert events[0].label == "Searching partner merchants"
    report = events[1].report
    assert kit.services.signer.verify_report(report)
    state = kit.services.signer.verify_state(events[2].state, max_bytes=10**6)
    assert state.partners_on and state.partners_on_at == 1
    assert state.conversation_id == start.conversation_id
    assert [r.report for r in state.partner_reports] == [report.report]
    [call] = search.calls
    assert call["question"] == "Do you have Triple Eight helmets?" and call["history"] == []
    assert call["llm"].who == "partners"
    done = events[3]
    assert done.trace_id and done.cost_usd == 0  # the fake subagent makes no model call


def test_button_without_the_subagent_is_an_error():
    trace: list[dict] = []
    kit = make_kit()
    events = press(kit, "Do you have Triple Eight helmets?", trace=trace)
    assert types(events) == ["step", "error"]
    assert events[-1].code == "internal" and events[-1].message == INTERNAL_ERROR
    assert [r["type"] for r in trace] == ["error"]


def test_a_failing_subagent_is_one_error_event():
    def broken(*args, **kwargs):
        raise RuntimeError("the partner catalog is down")

    kit = make_kit(partner_search=broken)
    events = press(kit, "Do you have Triple Eight helmets?")
    assert types(events) == ["step", "error"] and events[-1].code == "internal"


def test_button_passes_the_photo_only_when_sent():
    search = fake_partner_search()
    kit = make_kit(partner_search=search)
    photo = fixture_image("project-2020", "B01MYTOKV8")
    press(kit, "Find this helmet", photo=photo)
    press(kit, "Find a skateboard helmet")
    press(kit, "   ", photo=photo)
    assert [c["image"] for c in search.calls] == [photo, None, photo]
    assert search.calls[2]["question"] == PHOTO_QUESTION


def test_button_after_an_answer_searches_the_last_question():
    search = fake_partner_search()
    kit = make_kit(partner_search=search)
    events = press(
        kit,
        "Do you have mothman plush toys?",
        "We carry one in our extended range.",
        "Do you have Triple Eight helmets?",
        "We carry three of them.",
    )
    assert types(events) == ["step", "partner_report", "state", "done"]
    [call] = search.calls
    assert call["question"] == "Do you have Triple Eight helmets?"
    assert call["history"] == [
        {"role": "user", "content": "Do you have mothman plush toys?"},
        {"role": "assistant", "content": "We carry one in our extended range."},
    ]
    state = kit.services.signer.verify_state(events[2].state, max_bytes=10**6)
    assert state.partners_on_at == 2


def test_an_earlier_photo_only_message_reads_as_an_earlier_photo():
    search = fake_partner_search()
    kit = make_kit(partner_search=search)
    press(kit, "", "That looks like a skate helmet.", "Any in red?")
    assert search.calls[0]["history"] == [
        {"role": "user", "content": EARLIER_PHOTO_TEXT},
        {"role": "assistant", "content": "That looks like a skate helmet."},
    ]


def test_a_second_click_keeps_the_first_moment():
    kit = make_kit(partner_search=fake_partner_search())
    first = press(kit, "Do you have Triple Eight helmets?")
    state = kit.services.signer.verify_state(first[2].state, max_bytes=10**6)
    again = press(kit, "Helmets?", "We carry three.", "Any in red?", state=state)
    state = kit.services.signer.verify_state(again[2].state, max_bytes=10**6)
    assert state.partners_on_at == 1 and len(state.partner_reports) == 2


def test_a_report_that_would_overflow_the_state_is_refused():
    trace: list[dict] = []
    kit = make_kit(
        settings=make_settings(max_state_bytes=2000), partner_search=fake_partner_search()
    )
    events = press(kit, "Do you have Triple Eight helmets?", trace=trace)
    assert types(events) == ["step", "error"]
    assert events[-1].code == "partner_limit" and events[-1].message == PARTNER_LIMIT_TEXT
    assert [r["type"] for r in trace] == ["state_full"]
