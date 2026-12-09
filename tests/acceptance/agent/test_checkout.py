"""The checkout turn (spec 5.4): the shopper's Checkout press fills the simulated cart with what
they chose, priced in code, and the answer quotes the total under the same checks as any answer.
Typed turns offer the cart tools too, with no turn note."""

from datetime import UTC, datetime

from nackshop.agent.loop import run_turn
from nackshop.agent.prompts import (
    CHECKOUT_NOTE,
    PARTNER_FOLLOWUP_NOTE,
    TURN_NOTE_HEADING,
    static_prompt,
)
from nackshop.agent.state import ConversationState
from nackshop.agent.tools import TOOL_NAMES
from nackshop.contracts.cart import Cart
from nackshop.contracts.chat import ChatMessage, MessageKind
from nackshop.contracts.events import UNVERIFIED_OPEN
from nackshop.contracts.partners import PartnerReport
from nackshop.testing.llm import ScriptedReply
from nackshop.testing.partners import fixture_partner_products
from nackshop.testing.services import make_kit


def user(text: str) -> ChatMessage:
    return ChatMessage(role="user", content=text)


def assistant(text: str, citations: list[str] | None = None) -> ChatMessage:
    return ChatMessage(role="assistant", content=text, citations=citations or [])


def pressed(kind: MessageKind) -> ChatMessage:
    return ChatMessage(role="user", content="", kind=kind)


HISTORY = [
    user("skateboard helmet?"),
    assistant("The Triple Eight helmet is $33.81 (2020 listing).", ["B01MYTOKV8"]),
    pressed("checkout"),
]


def run(kit, messages, *, state=None, trace=None) -> list:
    return list(
        run_turn(
            messages,
            state=state or ConversationState(),
            photo=None,
            services=kit.services,
            settings=kit.settings,
            trace=trace,
        )
    )


def types(events) -> list[str]:
    return [e.type for e in events]


def text_of(events) -> str:
    [text] = [e for e in events if e.type == "text"]
    return text.delta


def verify(kit, events) -> ConversationState:
    [state] = [e for e in events if e.type == "state"]
    return kit.services.signer.verify_state(state.state, max_bytes=10**6)


def tool_names(request: dict) -> set[str]:
    return {tool["function"]["name"] for tool in request["tools"]}


def test_checkout_turn_adds_the_favoured_product_and_quotes_the_total():
    trace: list[dict] = []
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("cart_view", {})]),
            ScriptedReply(tool_calls=[("cart_add", {"product_id": "B01MYTOKV8"})]),
            ScriptedReply(
                content="I added the Triple Eight helmet. Your simulated total is "
                "$33.81; tell me if you'd like to change anything."
                "<sources>B01MYTOKV8</sources>"
            ),
        ]
    )
    events = run(kit, HISTORY, trace=trace)
    first = kit.llm.requests[0]["messages"]
    assert first[0]["content"].endswith(CHECKOUT_NOTE)
    assert first[-1]["content"] == "(The shopper pressed Checkout.)"
    assert tool_names(kit.llm.requests[0]) == set(TOOL_NAMES) - {"ask_partners"}
    assert types(events).count("cart") == 1 and UNVERIFIED_OPEN not in text_of(events)
    assert next(e for e in events if e.type == "citation").card.price_low == 33.81
    assert verify(kit, events).cart.subtotal == 33.81 and len(kit.llm.requests) == 3
    assert trace[0] == {"type": "turn", "kind": "checkout"}


def test_checkout_with_nothing_chosen_asks_and_leaves_the_cart():
    kit = make_kit([ScriptedReply(content="Which products would you like in your cart?")])
    events = run(kit, [user("hi"), pressed("checkout")])
    assert types(events) == ["text", "state", "done"]
    assert text_of(events) == "Which products would you like in your cart?"
    assert verify(kit, events).cart == Cart()


def test_checkout_adds_a_partner_product_from_the_state():
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("cart_add", {"product_id": "fx-p1"})]),
            ScriptedReply(
                content="I added the helmet from Skate Supply Co: a simulated total of $42.00. "
                "Tell me if you'd like to change anything.<sources>fx-p1</sources>"
            ),
        ]
    )
    report = PartnerReport(
        query_understood="Triple Eight helmet",
        records=fixture_partner_products()[:2],
        text="Two found.",
        created_at=datetime(2026, 12, 8, tzinfo=UTC),
        catalog_calls=1,
    )
    state = (
        ConversationState().with_partners_on(1).with_report(kit.services.signer.sign_report(report))
    )
    history = [
        user("Triple Eight helmet?"),
        assistant("Skate Supply Co has it new for $42.00 today.", ["fx-p1"]),
        pressed("checkout"),
    ]
    events = run(kit, history, state=state)
    assert kit.llm.requests[0]["messages"][0]["content"].endswith(CHECKOUT_NOTE)
    [cart] = [e.cart for e in events if e.type == "cart"]
    [line] = cart.lines
    assert (line.label, line.unit_price, line.card.merchant) == (
        "partner, today",
        42.0,
        "Skate Supply Co",
    )
    assert UNVERIFIED_OPEN not in text_of(events)
    after = verify(kit, events)
    assert after.cart == cart and after.partner_reports == state.partner_reports


def test_typed_turns_offer_the_cart_tools_without_a_note():
    trace: list[dict] = []
    kit = make_kit([ScriptedReply(content="Hi! What are you shopping for?")])
    run(kit, [user("hello")], trace=trace)
    [request] = kit.llm.requests
    assert {"cart_add", "cart_remove", "cart_view"} <= tool_names(request)
    system = request["messages"][0]["content"]
    assert system == static_prompt(partners_on=False)
    assert TURN_NOTE_HEADING not in system
    assert CHECKOUT_NOTE not in system and PARTNER_FOLLOWUP_NOTE not in system
    assert trace[0] == {"type": "turn", "kind": "text"}
