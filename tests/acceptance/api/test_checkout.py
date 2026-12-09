"""The pressed turns through `POST /api/chat` and `POST /api/partners` (spec 5.4): the Checkout
press fills the signed cart and returns it in the state, a Partners press belongs to
`/api/partners` only, and the trace says which kind of turn each was."""

import base64
import hashlib
import hmac
import json

from nackshop.agent.state import _STATE_DOMAIN, _b64
from nackshop.api.sse import parse_sse
from nackshop.testing.fixtures import fixture_image
from nackshop.testing.llm import ScriptedReply
from nackshop.testing.services import fake_partner_search, make_kit, make_settings
from tests.acceptance.api.conftest import msgs, refused, state_of, types

QUESTION = "skateboard helmet?"
ANSWER = "The Triple Eight helmet is $33.81 (2020 listing)."
CITED = f"{ANSWER}\n<sources>B01MYTOKV8</sources>"
ADDED = (
    "I added the Triple Eight helmet. Your simulated total is $33.81; "
    "tell me if you'd like to change anything.<sources>B01MYTOKV8</sources>"
)
CHECKOUT = {"role": "user", "content": "", "kind": "checkout"}
PARTNERS = {"role": "user", "content": "", "kind": "partners"}
FOLLOW_UP = ScriptedReply(content="Partner merchants have a few of these today.")


def first_turn(api) -> tuple[str, list[dict]]:
    """A typed search and a cited answer: the history a Checkout press follows, and its state."""
    resp = api.chat(QUESTION)
    [citation] = [e for e in parse_sse(resp.text) if e.type == "citation"]
    assert citation.card.product_id == "B01MYTOKV8"
    history = [
        {"role": "user", "content": QUESTION},
        {"role": "assistant", "content": ANSWER, "citations": ["B01MYTOKV8"]},
    ]
    return state_of(resp), history


def test_checkout_click_fills_the_cart_and_returns_it_in_the_state(serve):
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("search", {"text": QUESTION, "filters": {}})]),
            ScriptedReply(content=CITED),
            ScriptedReply(tool_calls=[("cart_add", {"product_id": "B01MYTOKV8"})]),
            ScriptedReply(content=ADDED),
        ]
    )
    api = serve(kit)
    state1, history = first_turn(api)
    resp2 = api.client.post("/api/chat", json={"messages": [*history, CHECKOUT], "state": state1})
    assert resp2.status_code == 200
    events = parse_sse(resp2.text)
    assert "cart" in types(events) and types(events)[-2:] == ["state", "done"]
    state2 = kit.services.signer.verify_state(events[-2].state, max_bytes=10**6)
    assert state2.cart.subtotal == 33.81
    assert [d["turn"] for d in api.traces.docs] == ["text", "checkout"]
    assert [d["kind"] for d in api.traces.docs] == ["chat", "chat"]


def test_the_cart_survives_a_later_typed_turn(serve):
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("cart_add", {"product_id": "B01MYTOKV8"})]),
            ScriptedReply(content=ADDED),
            ScriptedReply(tool_calls=[("cart_remove", {"product_id": "B01MYTOKV8"})]),
            ScriptedReply(content="The helmet is out of your cart."),
        ]
    )
    api = serve(kit)
    history = [
        {"role": "user", "content": QUESTION},
        {"role": "assistant", "content": ANSWER, "citations": ["B01MYTOKV8"]},
        CHECKOUT,
    ]
    state = state_of(api.client.post("/api/chat", json={"messages": history}))
    assert kit.services.signer.verify_state(state, max_bytes=10**6).cart.subtotal == 33.81
    later = [
        *history,
        {"role": "assistant", "content": ADDED, "citations": ["B01MYTOKV8"]},
        {"role": "user", "content": "drop it"},
    ]
    resp = api.client.post("/api/chat", json={"messages": later, "state": state})
    assert resp.status_code == 200
    final = kit.services.signer.verify_state(state_of(resp), max_bytes=10**6)
    assert final.cart.lines == [] and final.cart.subtotal == 0
    assert api.traces.docs[-1]["turn"] == "text"


def test_a_partners_press_on_chat_is_refused(serve):
    api = serve(make_kit(partner_search=fake_partner_search()))
    pressed = {"messages": [*msgs(QUESTION, ANSWER), PARTNERS]}
    refused(api.client.post("/api/chat", json=pressed), 400, "bad_request")
    # A photo doesn't turn the press into a typed question.
    photo = base64.b64encode(fixture_image("project-2020", "B01MYTOKV8")).decode()
    refused(
        api.client.post("/api/chat", json={"messages": [PARTNERS], "photo": photo}),
        400,
        "bad_request",
    )
    assert api.kit.llm.requests == []


def test_checkout_with_a_photo_is_refused(serve):
    api = serve(make_kit())
    photo = base64.b64encode(fixture_image("project-2020", "B01MYTOKV8")).decode()
    body = {"messages": [*msgs(QUESTION, ANSWER), CHECKOUT], "photo": photo}
    refused(api.client.post("/api/chat", json=body), 400, "bad_request")
    assert api.kit.llm.requests == []


def test_a_pressed_turn_must_be_a_user_message_the_server_can_read(serve):
    api = serve(make_kit())
    # The core's other refusals still hold with a Checkout press: it must come last.
    after = {"messages": [*msgs(QUESTION), CHECKOUT, {"role": "assistant", "content": ANSWER}]}
    refused(api.client.post("/api/chat", json=after), 400, "bad_request")


def test_checkout_too_long_counts_the_last_typed_message(serve):
    api = serve(make_kit(settings=make_settings(max_message_chars=20)))
    body = {"messages": [{"role": "user", "content": "x" * 21}, CHECKOUT]}
    refused(api.client.post("/api/chat", json=body), 413, "too_long")


def test_partners_streams_the_report_then_the_follow_up(serve):
    api = serve(make_kit([FOLLOW_UP], partner_search=fake_partner_search()))
    events = parse_sse(api.partners(QUESTION).text)
    kinds = types(events)
    assert kinds[0] == "step" and "partner_report" in kinds
    assert "text" in kinds and kinds[-2:] == ["state", "done"]
    [doc] = api.traces.docs
    assert doc["kind"] == "partners" and doc["turn"] == "partners"


def test_a_cart_edited_in_the_state_is_refused(serve):
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("cart_add", {"product_id": "B01MYTOKV8"})]),
            ScriptedReply(content=ADDED),
        ]
    )
    api = serve(kit)
    history = [{"role": "user", "content": QUESTION}, CHECKOUT]
    token = state_of(api.client.post("/api/chat", json={"messages": history}))
    payload, _, signature = token.partition(".")
    padded = payload + "=" * (-len(payload) % 4)
    document = json.loads(base64.urlsafe_b64decode(padded))
    document["cart"]["subtotal"] = 0.01
    edited = base64.urlsafe_b64encode(json.dumps(document).encode()).rstrip(b"=").decode()
    refused(
        api.client.post(
            "/api/chat", json={"messages": msgs("hi"), "state": f"{edited}.{signature}"}
        ),
        400,
        "bad_state",
    )
    assert len(kit.llm.requests) == 2  # only the first turn reached the model


def test_an_old_state_without_a_cart_is_accepted(serve):
    kit = make_kit([ScriptedReply(content="Hi! What are you shopping for?")])
    api = serve(kit)
    old = {
        "v": 1,
        "conversation_id": "a" * 32,
        "partners_on": False,
        "partners_on_at": None,
        "partner_reports": [],
    }
    payload = _b64(json.dumps(old).encode())
    secret = kit.settings.state_secret.get_secret_value().encode()
    mac = hmac.new(secret, _STATE_DOMAIN + payload.encode("ascii"), hashlib.sha256).digest()
    resp = api.chat("hello", state=f"{payload}.{_b64(mac)}")
    assert resp.status_code == 200
    final = kit.services.signer.verify_state(state_of(resp), max_bytes=10**6)
    assert final.conversation_id == "a" * 32 and final.cart.lines == [] and final.cart.subtotal == 0
