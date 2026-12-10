"""The partner button's turn (ARCHITECTURE.md 7.4, spec 5.3): the shopper's press turns partners
on, runs one partner search for their last typed question, returns the report inside the signed
state, and NACK follows up in a few sentences, on the same meter, under the same checks."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

from nackshop.agent import loop as loop_module
from nackshop.agent.loop import (
    FOLLOWUP_EXCLUDED_TOOLS,
    FOLLOWUP_FALLBACK_TEXT,
    FOLLOWUP_MIN_TIMEOUT_S,
    FOLLOWUP_NOTHING_FOUND_TEXT,
    INTERNAL_ERROR,
    PARTNER_LIMIT_TEXT,
    PARTNER_TIMEOUT_TEXT,
    run_partner_button,
    run_turn,
)
from nackshop.agent.prompts import EARLIER_PHOTO_TEXT, PARTNER_FOLLOWUP_NOTE, PHOTO_ONLY_TEXT
from nackshop.agent.state import ConversationState
from nackshop.agent.tools import partner_timeout_s
from nackshop.contracts.cart import Cart
from nackshop.contracts.chat import ChatMessage, MessageKind
from nackshop.contracts.events import UNVERIFIED_OPEN
from nackshop.contracts.partners import PartnerLimits
from nackshop.partners.prompts import PARTNER_PROMPT
from nackshop.partners.subagent import run_partner_search
from nackshop.testing.fixtures import fixture_image
from nackshop.testing.llm import ScriptedReply
from nackshop.testing.partners import FakePartnerCatalog, fixture_partner_products
from nackshop.testing.services import fake_partner_search, make_kit, make_settings

PHOTO_QUESTION = "Find products like the one in the shopper's photo."
FOLLOW_UP = ScriptedReply(content="Partner merchants have a few of these today.")
READING = ScriptedReply(tool_calls=[("get_products", {"ids": ["B01MYTOKV8"]})])


def user(text: str) -> ChatMessage:
    return ChatMessage(role="user", content=text)


def assistant(text: str, citations: list[str] | None = None) -> ChatMessage:
    return ChatMessage(role="assistant", content=text, citations=citations or [])


def pressed(kind: MessageKind) -> ChatMessage:
    return ChatMessage(role="user", content="", kind=kind)


HISTORY_WITH_PARTNERS_PRESSED = [
    user("skateboard helmet?"),
    assistant("The Triple Eight helmet is $33.81 (2020 listing).", ["B01MYTOKV8"]),
    pressed("partners"),
]


def msgs(*texts: str) -> list[ChatMessage]:
    """Alternating user and assistant messages, the user's first, then the Partners press."""
    return [
        ChatMessage(role="user" if i % 2 == 0 else "assistant", content=text)
        for i, text in enumerate(texts)
    ] + [pressed("partners")]


def button(kit, messages, *, state=None, photo=None, trace=None, **kwargs) -> list:
    return list(
        run_partner_button(
            messages,
            state=state or ConversationState(),
            photo=photo,
            services=kit.services,
            settings=kit.settings,
            trace=trace,
            **kwargs,
        )
    )


def press(kit, *texts, state=None, photo=None, trace=None) -> list:
    return button(kit, msgs(*texts), state=state, photo=photo, trace=trace)


def types(events) -> list[str]:
    return [e.type for e in events]


def client(create) -> SimpleNamespace:
    """A chat client whose `chat.completions.create` is `create`."""
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def of(events, kind: str) -> list:
    return [e for e in events if e.type == kind]


def text_of(events) -> str:
    [text] = of(events, "text")
    return text.delta


def verify(kit, events) -> ConversationState:
    [state] = of(events, "state")
    return kit.services.signer.verify_state(state.state, max_bytes=10**6)


def test_button_turns_partners_on_and_reports():
    search = fake_partner_search()
    kit = make_kit([FOLLOW_UP], partner_search=search)
    start = ConversationState()
    events = press(kit, "  Do you have Triple Eight helmets?  ", state=start)
    assert types(events) == ["step", "partner_report", "text", "state", "done"]
    assert events[0].label == "Searching partner merchants"
    report = events[1].report
    assert kit.services.signer.verify_report(report)
    state = verify(kit, events)
    assert state.partners_on and state.partners_on_at == 2  # the press is a user message too
    assert state.conversation_id == start.conversation_id
    assert [r.report for r in state.partner_reports] == [report.report]
    [call] = search.calls
    assert call["question"] == "Do you have Triple Eight helmets?"
    # F89: the history runs to the press, so it holds the question too, as the shopper typed it.
    assert call["history"] == [{"role": "user", "content": "  Do you have Triple Eight helmets?  "}]
    assert call["llm"].who == "partners"
    [done] = of(events, "done")
    assert done.trace_id and done.cost_usd > 0  # the follow-up's model call is metered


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


def test_a_partner_search_that_takes_too_long_ends_with_an_error(monkeypatch):
    settings = make_settings(tool_timeout_s=15.0)
    assert partner_timeout_s(settings) == PartnerLimits().timeout_s + 15.0  # as ask_partners
    monkeypatch.setattr(loop_module, "partner_timeout_s", lambda settings: 0.05)
    release = threading.Event()
    fake = fake_partner_search()

    def slow(*args, **kwargs):
        release.wait(5)
        return fake(*args, **kwargs)

    trace: list[dict] = []
    kit = make_kit([FOLLOW_UP], settings=settings, partner_search=slow)
    started = time.monotonic()
    try:
        events = press(kit, "Do you have Triple Eight helmets?", trace=trace)
    finally:
        release.set()
    assert time.monotonic() - started < 1.0
    assert types(events) == ["step", "error"]  # no report and no state: the state is unchanged
    assert events[-1].code == "unavailable" and events[-1].message == PARTNER_TIMEOUT_TEXT
    assert {"type": "error", "error": "partner_search_timeout"} in trace
    assert kit.llm.requests == []  # no follow-up


def test_the_press_must_be_the_last_message():
    search = fake_partner_search()
    kit = make_kit(partner_search=search)
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED[:2])
    assert types(events) == ["error"] and events[0].code == "internal"
    assert search.calls == [] and kit.llm.requests == []  # nothing ran, nothing was paid


def test_button_passes_the_photo_only_when_sent():
    search = fake_partner_search()
    kit = make_kit(partner_search=search)
    photo = fixture_image("project-2020", "B01MYTOKV8")
    press(kit, "Find this helmet", photo=photo)
    press(kit, "Find a skateboard helmet")
    press(kit, "   ", photo=photo)
    button(kit, [pressed("partners")], photo=photo)  # no typed message at all
    assert [c["image"] for c in search.calls] == [photo, None, photo, photo]
    assert search.calls[2]["question"] == PHOTO_QUESTION
    # The blank question is this search's photo-only message: its photo goes along (F89).
    assert search.calls[2]["history"] == [{"role": "user", "content": PHOTO_ONLY_TEXT}]
    assert search.calls[3]["question"] == PHOTO_QUESTION and search.calls[3]["history"] == []


def test_button_searches_the_last_typed_question():
    search = fake_partner_search()
    kit = make_kit([FOLLOW_UP], partner_search=search)
    events = press(
        kit,
        "Do you have mothman plush toys?",
        "We carry one in our extended range.",
        "Do you have Triple Eight helmets?",
        "We carry three of them.",
    )
    assert types(events) == ["step", "partner_report", "text", "state", "done"]
    [call] = search.calls
    assert call["question"] == "Do you have Triple Eight helmets?"
    # F89: everything before the press, the store's answer to the question included.
    assert call["history"] == [
        {"role": "user", "content": "Do you have mothman plush toys?"},
        {"role": "assistant", "content": "We carry one in our extended range."},
        {"role": "user", "content": "Do you have Triple Eight helmets?"},
        {"role": "assistant", "content": "We carry three of them."},
    ]
    assert verify(kit, events).partners_on_at == 3


def test_the_subagents_first_message_holds_the_stores_answer():
    # F89: the real subagent on the shared scripted model. Its first request's user message is
    # the conversation before the press, so it reads what the store identified and recommended.
    answer = "Those are narrow-neck bottles with Level 1 teats; try the Level 2 nipples."
    final = '{"partner_ids": [], "query_understood": "narrow-neck nipples", "text": "None fit."}'
    kit = make_kit(
        [ScriptedReply(content=final), FOLLOW_UP],
        partner_search=run_partner_search,
        partner_catalog=FakePartnerCatalog([]),
    )
    question = "The flow feels too slow. What should I get?"
    events = press(kit, question, answer)
    assert "partner_report" in types(events)
    first = kit.llm.requests[0]["messages"]
    assert first[0]["content"] == PARTNER_PROMPT  # the subagent's request, not the follow-up's
    sent = json.loads(first[1]["content"])
    assert sent["question"] == question
    assert sent["conversation"] == [
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ]


def test_an_earlier_photo_only_message_reads_as_an_earlier_photo():
    search = fake_partner_search()
    kit = make_kit([FOLLOW_UP], partner_search=search)
    press(kit, "", "That looks like a skate helmet.", "Any in red?")
    assert search.calls[0]["history"] == [
        {"role": "user", "content": EARLIER_PHOTO_TEXT},
        {"role": "assistant", "content": "That looks like a skate helmet."},
        {"role": "user", "content": "Any in red?"},
    ]


def test_a_second_click_keeps_the_first_moment():
    kit = make_kit([FOLLOW_UP, FOLLOW_UP], partner_search=fake_partner_search())
    first = press(kit, "Do you have Triple Eight helmets?")
    state = verify(kit, first)
    again = press(kit, "Helmets?", "We carry three.", "Any in red?", state=state)
    state = verify(kit, again)
    assert state.partners_on_at == 2 and len(state.partner_reports) == 2


def test_a_report_that_would_overflow_the_state_is_refused():
    trace: list[dict] = []
    kit = make_kit(
        settings=make_settings(max_state_bytes=2000), partner_search=fake_partner_search()
    )
    events = press(kit, "Do you have Triple Eight helmets?", trace=trace)
    assert types(events) == ["step", "error"]
    assert events[-1].code == "partner_limit" and events[-1].message == PARTNER_LIMIT_TEXT
    assert [r["type"] for r in trace] == ["state_full"]


# --- the follow-up -----------------------------------------------------------------------------


def test_button_reports_then_follows_up_in_one_voice():
    trace: list[dict] = []
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("get_products", {"ids": ["B01MYTOKV8"]})]),
            ScriptedReply(
                content="Skate Supply Co has it new for $42.00 today; ours is $33.81 "
                "(2020 listing).<sources>fx-p1, B01MYTOKV8</sources>"
            ),
        ],
        partner_search=fake_partner_search(),
        partner_catalog=FakePartnerCatalog([]),
    )
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED, trace=trace)
    assert types(events) == [
        "step",
        "partner_report",
        "step",
        "tool_call",
        "tool_result",
        "text",
        "citation",
        "citation",
        "state",
        "done",
    ]
    assert UNVERIFIED_OPEN not in text_of(events)  # the new report is evidence
    assert [e.catalog for e in of(events, "citation")] == ["partner", "project-2020"]
    assert of(events, "citation")[0].card.merchant == "Skate Supply Co"
    follow = kit.llm.requests[0]
    assert follow["messages"][0]["content"].endswith(PARTNER_FOLLOWUP_NOTE)
    assert "fx-p1" in follow["messages"][0]["content"]  # the report, in the partners-on prompt
    assert follow["messages"][-1]["content"] == "(The shopper pressed Partners.)"
    assert not {t["function"]["name"] for t in follow["tools"]} & FOLLOWUP_EXCLUDED_TOOLS
    assert events[-1].cost_usd == pytest.approx(sum(e.cost_usd for e in kit.ledger.entries))
    assert {e.purpose for e in kit.ledger.entries} == {"partner_followup"}
    assert {e.who for e in kit.ledger.entries} == {"agent"}
    assert {"type": "turn", "kind": "partners"} in trace
    assert (
        verify(kit, events).partner_reports[0].report
        == of(events, "partner_report")[0].report.report
    )


def test_follow_up_failure_still_returns_the_report_and_state():
    trace: list[dict] = []
    kit = make_kit([], partner_search=fake_partner_search(), partner_catalog=FakePartnerCatalog([]))
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED, trace=trace)
    assert types(events) == ["step", "partner_report", "text", "state", "done"]
    assert text_of(events) == FOLLOWUP_FALLBACK_TEXT
    state = verify(kit, events)
    assert state.partners_on and len(state.partner_reports) == 1
    assert {"type": "followup_error"} in trace


def test_a_follow_up_failing_after_a_tool_step_still_returns_the_state():
    kit = make_kit(
        [ScriptedReply(tool_calls=[("get_products", {"ids": ["B01MYTOKV8"]})])],
        partner_search=fake_partner_search(),
    )
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED)
    assert types(events)[-3:] == ["text", "state", "done"] and "error" not in types(events)
    assert text_of(events) == FOLLOWUP_FALLBACK_TEXT
    assert verify(kit, events).partners_on


@pytest.mark.parametrize(
    ("products", "expected"),
    [(None, FOLLOWUP_FALLBACK_TEXT), ([], FOLLOWUP_NOTHING_FOUND_TEXT)],
    ids=["offers", "no-offers"],
)
@pytest.mark.parametrize("how", ["fails", "gives-up"])
def test_the_fallback_claims_offers_only_when_the_report_has_some(products, expected, how):
    search = fake_partner_search(products)
    if how == "fails":  # the scripted model has no reply: the follow-up's first call raises
        kit = make_kit([], partner_search=search)
    else:  # every step reads a listing, up to the cap: no answer
        settings = make_settings(followup_max_steps=2)
        kit = make_kit([READING, READING], settings=settings, partner_search=search)
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED)
    [report] = of(events, "partner_report")
    assert bool(report.report.report.records) == (products is None)
    assert text_of(events) == expected
    assert types(events)[-2:] == ["state", "done"]


def test_records_without_offers_count_as_nothing_found():
    offerless = [p.model_copy(update={"offers": []}) for p in fixture_partner_products()[:2]]
    kit = make_kit([], partner_search=fake_partner_search(offerless))  # the follow-up fails
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED)
    [report] = of(events, "partner_report")
    assert report.report.report.records  # records, but nothing on offer
    assert text_of(events) == FOLLOWUP_NOTHING_FOUND_TEXT
    assert types(events)[-2:] == ["state", "done"]


@pytest.mark.parametrize(
    ("search_s", "choices"),
    [
        (55.0, ["auto", "auto", "auto", "none"]),  # 45 s left: forced once 45 s have passed
        (90.0, ["auto", "auto", "none"]),  # 10 s left: the follow-up still gets 30 s
    ],
    ids=["what-is-left", "the-floor"],
)
def test_the_follow_up_shares_the_requests_deadline(search_s, choices):
    assert FOLLOWUP_MIN_TIMEOUT_S == 30.0
    now = [0.0]
    fake = fake_partner_search()

    def slow_search(*args, **kwargs):
        now[0] += search_s
        return fake(*args, **kwargs)

    kit = make_kit(
        [READING, READING, READING, FOLLOW_UP],
        settings=make_settings(turn_timeout_s=100.0),
        partner_search=slow_search,
    )
    scripted = kit.llm

    def slow_model(**kwargs):  # every model call takes 20 s
        now[0] += 20.0
        return scripted.chat.completions.create(**kwargs)

    kit.services.chat = client(slow_model)
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED, clock=lambda: now[0])
    assert [r["tool_choice"] for r in scripted.requests] == choices
    assert types(events)[-2:] == ["state", "done"]


def test_the_partner_search_and_the_follow_up_share_one_meter():
    fake = fake_partner_search()

    def paying_search(history, question, image, llm, catalog, limits, *, model, judge=None):
        llm.chat.completions.create(model=model, messages=[{"role": "user", "content": question}])
        return fake(history, question, image, llm, catalog, limits, model=model, judge=judge)

    kit = make_kit(
        [ScriptedReply(content="{}", prompt_tokens=2000, completion_tokens=300), FOLLOW_UP],
        partner_search=paying_search,
    )
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED)
    spend = {(e.who, e.purpose): e.cost_usd for e in kit.ledger.entries}
    assert set(spend) == {("partners", "partner_button"), ("agent", "partner_followup")}
    assert all(cost > 0 for cost in spend.values())
    [done] = of(events, "done")
    assert done.cost_usd == pytest.approx(sum(spend.values()))


def test_follow_up_cannot_search_partners_or_touch_the_cart():
    trace: list[dict] = []
    search = fake_partner_search()
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("ask_partners", {"request": "red helmets"})]),
            ScriptedReply(tool_calls=[("cart_add", {"product_id": "fx-p1"})]),
            ScriptedReply(
                content="Skate Supply Co has it new for $42.00 today.<sources>fx-p1</sources>"
            ),
        ],
        partner_search=search,
    )
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED, trace=trace)
    refusals = [r for r in trace if r["type"] == "gate_refusal"]
    assert [(r["name"], r["reason"]) for r in refusals] == [
        ("ask_partners", "not_offered"),
        ("cart_add", "not_offered"),
    ]
    assert [e.summary for e in of(events, "tool_result")] == [
        "ask_partners isn't available in this turn.",
        "cart_add isn't available in this turn.",
    ]
    assert len(search.calls) == 1 and "cart" not in types(events)
    assert types(events).count("partner_report") == 1
    state = verify(kit, events)
    assert state.cart == Cart() and len(state.partner_reports) == 1


def test_follow_up_step_cap():
    settings = make_settings(followup_max_steps=2)
    reading = ScriptedReply(tool_calls=[("get_products", {"ids": ["B01MYTOKV8"]})])
    kit = make_kit([reading, reading], settings=settings, partner_search=fake_partner_search())
    events = button(kit, HISTORY_WITH_PARTNERS_PRESSED)
    assert len(kit.llm.requests) == 2 and kit.llm.requests[1]["tool_choice"] == "none"
    assert text_of(events) == FOLLOWUP_FALLBACK_TEXT  # it gave up: the fixed sentence, not GAVE_UP
    assert types(events)[-2:] == ["state", "done"]

    # The cap is the follow-up's own: a typed turn on the same settings keeps `max_steps`.
    kit = make_kit([reading, reading, FOLLOW_UP], settings=settings)
    typed = run_turn(
        [user("skateboard helmet?")],
        state=ConversationState(),
        photo=None,
        services=kit.services,
        settings=kit.settings,
    )
    assert text_of(list(typed)) == FOLLOW_UP.content
    assert [r["tool_choice"] for r in kit.llm.requests] == ["auto", "auto", "auto"]
