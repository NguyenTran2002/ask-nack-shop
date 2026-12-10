"""Carried tool results (decision drafted as F77, `nackshop.agent.carry`) through the agent loop,
on a scripted model: a turn's record on its `state` event, re-fed as real history before its
answer in a later turn, its results counted as evidence, its photos rebuilt under the request's
image cap, the shopper's earlier photos, the partner button's record, and a request that carries
nothing building exactly what it built before."""

import base64
import io

import httpx
import openai
import pytest
from PIL import Image

from nackshop.agent.carry import (
    PHOTO_DROPPED,
    Carried,
    verified_records,
)
from nackshop.agent.loop import run_partner_button, run_turn
from nackshop.agent.photos import ProductPhotos
from nackshop.agent.prompts import (
    PARTNER_FOLLOWUP_NOTE,
    PARTNER_FOLLOWUP_NOTE_CARRIED,
    PHOTO_ONLY_TEXT,
)
from nackshop.agent.state import ConversationState
from nackshop.contracts.cart import Cart
from nackshop.contracts.chat import ChatMessage
from nackshop.contracts.events import UNVERIFIED_OPEN
from nackshop.contracts.records import CarriedPhoto, CarriedPhotos, TurnRecord
from nackshop.testing import fixture_image, fixture_records
from nackshop.testing.llm import ScriptedReply
from nackshop.testing.services import fake_partner_search, make_kit, make_settings

QUESTION = "Do you have a skateboard helmet?"
HELMET = "B01MYTOKV8"  # Triple Eight, $33.81
TRIPLE_EIGHT = f"The Triple Eight helmet is $33.81.\n<sources>{HELMET}</sources>"
FOLLOW_UP = "How much was it again?"
AGAIN = f"It is $33.81.\n<sources>{HELMET}</sources>"
RECORDS = {r.id: r for r in fixture_records("project-2020") + fixture_records("extended-2023")}
BY_URL = {r.main_image_url: r for r in RECORDS.values()}


def search(text: str = "skateboard helmet", **filters) -> tuple[str, dict]:
    return ("search", {"text": text, "filters": filters})


def read(*ids: str) -> tuple[str, dict]:
    return ("get_products", {"ids": list(ids)})


def of(events, kind: str) -> list:
    return [e for e in events if e.type == kind]


def text_of(events) -> str:
    return "".join(e.delta for e in of(events, "text"))


class Download:
    """The photo download: each fixture record's synthetic photo (at 500 px) by its URL."""

    def __init__(self):
        self.urls: list[str] = []

    def __call__(self, url: str, timeout_s: float, max_bytes: int) -> bytes:
        self.urls.append(url)
        record = BY_URL[url]
        out = io.BytesIO()
        with Image.open(io.BytesIO(fixture_image(record.catalog, record.id))) as image:
            image.convert("RGB").resize((500, 500)).save(out, format="JPEG")
        return out.getvalue()


def with_photos(kit, download: Download | None = None) -> Download:
    download = download or Download()
    kit.services.product_photos = ProductPhotos(
        download,
        hosts=kit.settings.photo_hosts,
        sides={"listing": kit.settings.photo_listing_px, "thumb": kit.settings.photo_thumb_px},
        max_bytes=kit.settings.photo_max_bytes,
        cache_entries=kit.settings.photo_cache_entries,
    )
    return download


def first_turn(kit, *, question=QUESTION, photo=None, trace=None):
    """Turn 1 on a fresh conversation: its events, its answer message (with the record its state
    event carried) and the verified state."""
    events = list(
        run_turn(
            [ChatMessage(role="user", content=question)],
            state=ConversationState(),
            photo=photo,
            services=kit.services,
            settings=kit.settings,
            trace=trace,
        )
    )
    [state_event] = of(events, "state")
    state = kit.services.signer.verify_state(state_event.state, max_bytes=10**7)
    cited = [e.product_id for e in of(events, "citation")]
    answer = ChatMessage(
        role="assistant", content=text_of(events), citations=cited, record=state_event.record
    )
    return events, answer, state


def carried_for(kit, messages, state) -> Carried:
    records, _ = verified_records(
        messages,
        signer=kit.services.signer,
        settings=kit.settings,
        conversation_id=state.conversation_id,
    )
    return Carried(records=records)


def next_turn(kit, messages, state, *, carried=None, photo=None, trace=None):
    carried = carried_for(kit, messages, state) if carried is None else carried
    return list(
        run_turn(
            messages,
            state=state,
            photo=photo,
            services=kit.services,
            settings=kit.settings,
            carried=carried,
            trace=trace,
        )
    )


def helmet_kit(*later: ScriptedReply, settings=None):
    """Turn 1 searches, reads the helmet and answers; `later` are the next turns' replies."""
    return make_kit(
        [
            ScriptedReply(tool_calls=[search()]),
            ScriptedReply(tool_calls=[read(HELMET)]),
            ScriptedReply(content=TRIPLE_EIGHT),
            *later,
        ],
        settings=settings,
    )


def roles(request: dict) -> list[str]:
    out = []
    for m in request["messages"]:
        names = [c["function"]["name"] for c in m.get("tool_calls") or []]
        out.append(f"{m['role']}:{','.join(names)}" if names else m["role"])
    return out


def images_in(request: dict) -> int:
    return sum(
        1
        for m in request["messages"]
        if isinstance(m.get("content"), list)
        for p in m["content"]
        if p.get("type") == "image_url"
    )


# --- the record --------------------------------------------------------------------------------


def test_a_turn_that_ran_tools_sends_its_signed_record_on_the_state_event():
    kit = helmet_kit()
    trace: list[dict] = []
    events, answer, state = first_turn(kit, trace=trace)
    assert [e.type for e in events][-2:] == ["state", "done"]
    record = kit.services.signer.verify_record(
        answer.record,
        max_bytes=kit.settings.max_record_bytes,
        conversation_id=state.conversation_id,
    )
    assert [[c.name for c in step.calls] for step in record.steps] == [["search"], ["get_products"]]
    # Each result is the very text the model read in its turn.
    tool_msgs = [m for m in kit.llm.requests[2]["messages"] if m["role"] == "tool"]
    assert [r.content for s in record.steps for r in s.results] == [m["content"] for m in tool_msgs]
    assert [r.evidence for s in record.steps for r in s.results] == ["exact", "exact"]
    assert HELMET in {card.product_id for card in record.cards}
    [noted] = [r for r in trace if r["type"] == "record"]
    assert noted == {"type": "record", "bytes": len(answer.record), "steps": 2}


def test_a_turn_without_tools_or_with_carrying_off_sends_no_record():
    kit = make_kit([ScriptedReply(content="Hi! What are you shopping for?")])
    [state] = of(
        run_turn(
            [ChatMessage(role="user", content="hi")],
            state=ConversationState(),
            photo=None,
            services=kit.services,
            settings=kit.settings,
        ),
        "state",
    )
    assert state.record is None
    off = helmet_kit(settings=make_settings(carry_tool_results=False))
    _, answer, _ = first_turn(off)
    assert answer.record is None


def test_a_record_longer_than_the_limit_is_not_sent():
    kit = helmet_kit(settings=make_settings(max_record_bytes=1024))
    trace: list[dict] = []
    _, answer, _ = first_turn(kit, trace=trace)
    assert answer.record is None
    [noted] = [r for r in trace if r["type"] == "record_too_large"]
    assert noted["bytes"] > 1024 and noted["steps"] == 2


# --- re-fed as history -------------------------------------------------------------------------


def test_the_records_tool_exchanges_come_back_before_their_answer_in_order():
    kit = helmet_kit(ScriptedReply(content=AGAIN))
    _, answer, state = first_turn(kit)
    turn1_last = kit.llm.requests[2]["messages"]
    events = next_turn(
        kit,
        [
            ChatMessage(role="user", content=QUESTION),
            answer,
            ChatMessage(role="user", content=FOLLOW_UP),
        ],
        state,
    )
    request = kit.llm.requests[3]
    assert roles(request) == [
        "system",
        "user",
        "assistant:search",
        "tool",
        "assistant:get_products",
        "tool",
        "assistant",
        "user",
    ]
    # The re-fed exchange is exactly what turn 1's model read: its calls and results.
    assert request["messages"][2:6] == turn1_last[2:6]
    assert request["messages"][6]["content"].startswith("The Triple Eight helmet is $33.81.")
    assert request["messages"][-1] == {"role": "user", "content": FOLLOW_UP}
    # The follow-up read nothing again and its answer stands: price and citation from turn 1.
    assert of(events, "tool_call") == []
    assert text_of(events) == "It is $33.81." and UNVERIFIED_OPEN not in text_of(events)
    [citation] = of(events, "citation")
    assert citation.product_id == HELMET and citation.card.price_low == 33.81


def test_the_prompt_says_earlier_turns_are_carried_only_when_they_are():
    kit = helmet_kit(ScriptedReply(content=AGAIN))
    _, answer, state = first_turn(kit)
    plain = kit.llm.requests[0]["messages"][0]["content"]
    assert "Tool results from earlier turns are gone." in plain
    next_turn(
        kit,
        [
            ChatMessage(role="user", content=QUESTION),
            answer,
            ChatMessage(role="user", content=FOLLOW_UP),
        ],
        state,
    )
    carried = kit.llm.requests[3]["messages"][0]["content"]
    assert "Tool results from earlier turns are gone." not in carried
    assert "The store keeps the tool results of this conversation's recent turns" in carried


def test_a_tampered_record_is_dropped_and_its_numbers_never_count(caplog):
    kit = helmet_kit(ScriptedReply(content=AGAIN), ScriptedReply(content=AGAIN))
    _, answer, state = first_turn(kit)
    payload, sig = answer.record.split(".")
    tampered = answer.model_copy(
        update={"record": payload[:-2] + ("AA" if payload[-2:] != "AA" else "BB") + "." + sig}
    )
    messages = [
        ChatMessage(role="user", content=QUESTION),
        tampered,
        ChatMessage(role="user", content=FOLLOW_UP),
    ]
    carried = carried_for(kit, messages, state)
    assert carried.records == {} and "didn't verify" in caplog.text
    events = next_turn(kit, messages, state, carried=carried)
    request = kit.llm.requests[3]
    assert roles(request) == ["system", "user", "assistant", "user"]  # nothing re-fed
    assert "Tool results from earlier turns are gone." in request["messages"][0]["content"]
    # The figure is flagged and the citation dropped: nothing this turn supports them.
    assert f"{UNVERIFIED_OPEN}$33.81" in text_of(events)
    assert of(events, "citation") == []


def test_a_record_from_another_conversation_is_dropped():
    kit = helmet_kit()
    _, answer, _ = first_turn(kit)
    fresh = ConversationState()  # a new conversation, as after an order
    messages = [
        ChatMessage(role="user", content=QUESTION),
        answer,
        ChatMessage(role="user", content=FOLLOW_UP),
    ]
    assert carried_for(kit, messages, fresh).records == {}


def test_a_request_that_carries_nothing_builds_exactly_what_it_built_before():
    # The e2e eval's single-turn requests: carrying on or off, the model reads the same requests.
    def requests(settings):
        kit = helmet_kit(settings=settings)
        with_photos(kit)
        run_list = list(
            run_turn(
                [ChatMessage(role="user", content=QUESTION)],
                state=ConversationState(conversation_id="0" * 32),
                photo=fixture_image("project-2020", HELMET),
                services=kit.services,
                settings=settings,
            )
        )
        return kit.llm.requests, [e for e in run_list if e.type not in ("state", "done")]

    on, events_on = requests(make_settings())
    off, events_off = requests(make_settings(carry_tool_results=False))
    assert on == off and events_on == events_off


def test_carrying_off_ignores_any_record():
    settings = make_settings(carry_tool_results=False)
    kit = helmet_kit(ScriptedReply(content=AGAIN))
    _, answer, state = first_turn(kit)  # signed with carrying on
    messages = [
        ChatMessage(role="user", content=QUESTION),
        answer,
        ChatMessage(role="user", content=FOLLOW_UP),
    ]
    carried = carried_for(kit, messages, state)
    assert carried.records
    list(
        run_turn(
            messages,
            state=state,
            photo=None,
            services=kit.services,
            settings=settings,
            carried=carried,
        )
    )
    assert roles(kit.llm.requests[3]) == ["system", "user", "assistant", "user"]
    assert verified_records(
        messages,
        signer=kit.services.signer,
        settings=settings,
        conversation_id=state.conversation_id,
    ) == ({}, 0)


def test_a_new_call_never_reuses_a_carried_call_id():
    # The provider's ID, or the loop's own fallback, never repeats one a carried turn holds.
    kit = helmet_kit()
    _, answer, state = first_turn(kit)  # its calls are call_0_0 and call_1_0
    replies = [
        ScriptedReply(tool_calls=[read(HELMET)]),  # request 3 names it call_3_0
        ScriptedReply(content=AGAIN),
    ]
    kit.llm.replies.extend(replies)
    record = kit.services.signer.verify_record(
        answer.record, max_bytes=10**6, conversation_id=state.conversation_id
    )
    # Rename turn 1's first call to the ID the next call will get, and sign it again.
    clash = record.model_copy(deep=True)
    clash.steps[0].calls[0].id = "call_3_0"
    clash.steps[0].results[0].call_id = "call_3_0"
    answer = answer.model_copy(update={"record": kit.services.signer.sign_record(clash)})
    messages = [
        ChatMessage(role="user", content=QUESTION),
        answer,
        ChatMessage(role="user", content=FOLLOW_UP),
    ]
    events = next_turn(kit, messages, state)
    [call] = of(events, "tool_call")
    assert call.call_id == "nack_0_0"
    ids = [c["id"] for m in kit.llm.requests[4]["messages"] for c in m.get("tool_calls") or []]
    assert ids == ["call_3_0", "call_1_0", "nack_0_0"]


def test_an_earlier_cart_total_that_no_longer_matches_the_cart_fails_the_checks():
    cubes = "1604189274"  # $17.53
    total = "Both are in your cart: the total is $51.34."
    kit = make_kit(
        [
            ScriptedReply(
                tool_calls=[
                    ("cart_add", {"product_id": HELMET, "quantity": 1}),
                    ("cart_add", {"product_id": cubes, "quantity": 1}),
                ]
            ),
            ScriptedReply(content=total),
            # Turn 2, after the cubes left the cart: the old total is drafted twice (the repair).
            ScriptedReply(content="Your cart total is $51.34."),
            ScriptedReply(content="Your cart total is $51.34."),
            # Turn 2 again, with the cart unchanged: the same figure stands, from the state.
            ScriptedReply(content="Your cart total is $51.34."),
        ]
    )
    events, answer, state = first_turn(kit, question="Add the helmet and the cubes")
    assert text_of(events) == total and UNVERIFIED_OPEN not in text_of(events)
    assert state.cart.subtotal == 51.34
    helmet_only = state.with_cart(
        Cart.from_lines([line for line in state.cart.lines if line.card.product_id == HELMET])
    )
    messages = [
        ChatMessage(role="user", content="Add the helmet and the cubes"),
        answer,
        ChatMessage(role="user", content="What's my total now?"),
    ]
    events = next_turn(kit, messages, helmet_only)
    assert f"{UNVERIFIED_OPEN}$51.34" in text_of(events)
    # The carried cart results stay in the history, as text.
    request = kit.llm.requests[2]
    tool_msgs = [m["content"] for m in request["messages"] if m["role"] == "tool"]
    assert len(tool_msgs) == 2 and "51.34" in tool_msgs[1]
    events = next_turn(kit, messages, state)
    assert text_of(events) == "Your cart total is $51.34."


def test_a_carried_calculation_over_an_earlier_carts_figures_counts_for_nothing():
    # The reviewer's reproduction (I1): turn 1 sums the cart with `calculate`; once the cubes have
    # left the cart, that sum must not let the old total pass.
    cubes = "1604189274"  # $17.53

    def turn_two_text(with_calc: bool) -> str:
        turn1 = [
            ScriptedReply(
                tool_calls=[
                    ("cart_add", {"product_id": HELMET, "quantity": 1}),
                    ("cart_add", {"product_id": cubes, "quantity": 1}),
                ]
            )
        ]
        if with_calc:
            turn1.append(
                ScriptedReply(tool_calls=[("calculate", {"op": "sum", "values": [33.81, 17.53]})])
            )
        kit = make_kit(
            [
                *turn1,
                ScriptedReply(content="Both are in your cart: the total is $51.34."),
                ScriptedReply(content="Your cart total is $51.34."),
                ScriptedReply(content="Your cart total is $51.34."),
            ]
        )
        events, answer, state = first_turn(kit, question="Add the helmet and the cubes")
        assert UNVERIFIED_OPEN not in text_of(events)
        if with_calc:  # in its own turn the sum counted: its inputs were that turn's cart results
            [record] = carried_for(
                kit,
                [
                    ChatMessage(role="user", content="q"),
                    answer,
                    ChatMessage(role="user", content="q"),
                ],
                state,
            ).records.values()
            [calc] = [r for s in record.steps for r in s.results if r.name == "calculate"]
            assert calc.evidence == "exact"
        helmet_only = state.with_cart(
            Cart.from_lines([ln for ln in state.cart.lines if ln.card.product_id == HELMET])
        )
        messages = [
            ChatMessage(role="user", content="Add the helmet and the cubes"),
            answer,
            ChatMessage(role="user", content="What's my total now?"),
        ]
        return text_of(next_turn(kit, messages, helmet_only))

    assert f"{UNVERIFIED_OPEN}$51.34" in turn_two_text(with_calc=False)
    assert f"{UNVERIFIED_OPEN}$51.34" in turn_two_text(with_calc=True)


def test_a_carried_calculation_over_carried_listing_prices_still_counts():
    # Settled again, a calculation whose inputs still stand counts as before.
    kit = helmet_kit(
        ScriptedReply(tool_calls=[("calculate", {"op": "product", "values": [33.81, 2]})]),
        ScriptedReply(content="Two of them come to $67.62."),
        ScriptedReply(content="Two would be $67.62, as before."),
    )
    events, answer, state = first_turn(kit, question=QUESTION)
    # first_turn played the helmet turn; play the calculation as turn 2, then ask again in turn 3.
    messages = [
        ChatMessage(role="user", content=QUESTION),
        answer,
        ChatMessage(role="user", content="And two?"),
    ]
    events2 = next_turn(kit, messages, state)
    assert text_of(events2) == "Two of them come to $67.62."
    [state2] = of(events2, "state")
    answer2 = ChatMessage(role="assistant", content=text_of(events2), record=state2.record)
    later = [*messages, answer2, ChatMessage(role="user", content="Remind me?")]
    new_state = kit.services.signer.verify_state(state2.state, max_bytes=10**7)
    assert text_of(next_turn(kit, later, new_state)) == "Two would be $67.62, as before."


def test_the_re_fed_text_budget_drops_the_oldest_records_and_says_so():
    settings = make_settings()
    kit = helmet_kit(ScriptedReply(content=AGAIN), settings=settings)
    _, answer, state = first_turn(kit)
    record = kit.services.signer.verify_record(
        answer.record, max_bytes=10**6, conversation_id=state.conversation_id
    )
    from nackshop.agent.carry import record_chars

    tight = make_settings(carried_text_chars=record_chars(record) - 1)
    messages = [
        ChatMessage(role="user", content=QUESTION),
        answer,
        ChatMessage(role="user", content=FOLLOW_UP),
    ]
    trace: list[dict] = []
    carried = carried_for(kit, messages, state)
    list(
        run_turn(
            messages,
            state=state,
            photo=None,
            services=kit.services,
            settings=tight,
            carried=carried,
            trace=trace,
        )
    )
    assert roles(kit.llm.requests[3]) == ["system", "user", "assistant", "user"]
    [note] = [r for r in trace if r["type"] == "carried"]
    assert (note["answers"], note["records_over_budget"], note["carried_chars"]) == (0, 1, 0)


def test_a_context_length_refusal_is_never_taken_for_a_photo_refusal():
    kit = make_kit([ScriptedReply(content="Glad to help!")])
    with_photos(kit)
    state = ConversationState()
    record = _many_photos_record(state, 4)
    messages = [
        ChatMessage(role="user", content=QUESTION),
        ChatMessage(role="assistant", content="a1"),
        ChatMessage(role="user", content=FOLLOW_UP),
    ]

    class TooLong:
        def __init__(self):
            self.calls, self.chat, self.completions = 0, self, self

        def create(self, **kwargs):
            self.calls += 1
            response = httpx.Response(400, request=httpx.Request("POST", "http://x"))
            message = (
                "This endpoint's maximum context length is 1048576 tokens. However, you requested "
                "about 1200000 tokens."
            )
            body = {"message": message, "code": 400}
            raise openai.BadRequestError("Provider returned error", response=response, body=body)

    chat = TooLong()
    kit.services.chat = chat
    trace: list[dict] = []
    events = next_turn(kit, messages, state, carried=Carried(records={1: record}), trace=trace)
    assert chat.calls == 1  # no retry without photos
    assert of(events, "error") and not [r for r in trace if r["type"] == "photos_dropped"]


def test_a_recorder_failure_never_fails_the_turn(monkeypatch, caplog):
    import nackshop.agent.carry as carry

    def broken(**kwargs):
        raise ValueError("a future result shape")

    monkeypatch.setattr(carry, "CarriedResult", broken)
    kit = helmet_kit()
    events, answer, _ = first_turn(kit)  # a single turn, as the e2e eval runs one
    assert text_of(events).startswith("The Triple Eight helmet is $33.81.")
    assert answer.record is None and "could not note a step" in caplog.text


def test_carried_photos_are_fetched_inside_the_turns_deadline(monkeypatch):
    import nackshop.agent.loop as loop

    calls: list[str] = []
    real = loop.rebuild

    def watched(*args, **kwargs):
        calls.append("rebuild")
        return real(*args, **kwargs)

    def clock() -> float:
        calls.append("clock")
        return 0.0

    monkeypatch.setattr(loop, "rebuild", watched)
    kit = helmet_kit(ScriptedReply(content=AGAIN))
    _, answer, state = first_turn(kit)
    messages = [
        ChatMessage(role="user", content=QUESTION),
        answer,
        ChatMessage(role="user", content=FOLLOW_UP),
    ]
    list(
        run_turn(
            messages,
            state=state,
            photo=None,
            services=kit.services,
            settings=kit.settings,
            carried=carried_for(kit, messages, state),
            clock=clock,
        )
    )
    assert calls[:2] == ["clock", "rebuild"]  # the deadline's start comes first


def test_the_trace_counts_earlier_photos_after_the_cap():
    settings = make_settings(request_image_cap=2)
    kit = make_kit([ScriptedReply(content="Glad to help!")], settings=settings)
    photo = fixture_image("project-2020", HELMET)
    messages = [
        ChatMessage(role="user", content="one"),
        ChatMessage(role="assistant", content="a"),
        ChatMessage(role="user", content="two"),
        ChatMessage(role="assistant", content="b"),
        ChatMessage(role="user", content="three"),
        ChatMessage(role="assistant", content="c"),
        ChatMessage(role="user", content="now"),
    ]
    trace: list[dict] = []
    next_turn(
        kit,
        messages,
        ConversationState(),
        carried=Carried(photos={0: photo, 2: photo, 4: photo}),
        trace=trace,
    )
    [note] = [r for r in trace if r["type"] == "carried"]
    assert (note["photos_attached"], note["photos_capped"]) == (2, 1)
    assert images_in(kit.llm.requests[0]) == 2


# --- photos ------------------------------------------------------------------------------------


def test_the_records_photos_are_rebuilt_from_their_ids_and_sizes():
    kit = helmet_kit(ScriptedReply(content=AGAIN))
    download = with_photos(kit)
    _, answer, state = first_turn(kit)
    record = kit.services.signer.verify_record(
        answer.record, max_bytes=10**6, conversation_id=state.conversation_id
    )
    sizes = [(p.product_id, p.size, p.status) for s in record.steps for p in s.photos.photos]
    assert (HELMET, "listing", "sent") in sizes and any(size == "thumb" for _, size, _ in sizes)
    turn1 = [m for m in kit.llm.requests[2]["messages"] if isinstance(m.get("content"), list)]
    fetched = len(download.urls)
    next_turn(
        kit,
        [
            ChatMessage(role="user", content=QUESTION),
            answer,
            ChatMessage(role="user", content=FOLLOW_UP),
        ],
        state,
    )
    again = [m for m in kit.llm.requests[3]["messages"] if isinstance(m.get("content"), list)]
    assert again == turn1  # the same photo messages, image for image
    assert len(download.urls) == fetched  # from the cache


def test_rebuilt_photos_come_from_the_records_own_cards_through_the_fetcher():
    kit = helmet_kit(ScriptedReply(content=AGAIN))
    with_photos(kit)
    _, answer, state = first_turn(kit)
    cold = with_photos(kit)  # a fresh process: an empty cache
    next_turn(
        kit,
        [
            ChatMessage(role="user", content=QUESTION),
            answer,
            ChatMessage(role="user", content=FOLLOW_UP),
        ],
        state,
    )
    assert RECORDS[HELMET].main_image_url in cold.urls
    assert all(url in BY_URL for url in cold.urls)


def test_the_shoppers_earlier_photo_goes_back_on_its_question():
    kit = helmet_kit(ScriptedReply(content=AGAIN))
    photo = fixture_image("project-2020", HELMET)
    _, answer, state = first_turn(kit, question="", photo=photo)
    messages = [
        ChatMessage(role="user", content=""),
        answer,
        ChatMessage(role="user", content=FOLLOW_UP),
    ]
    carried = Carried(records=carried_for(kit, messages, state).records, photos={0: photo})
    next_turn(kit, messages, state, carried=carried)
    question = kit.llm.requests[3]["messages"][1]
    assert question["content"][0] == {"type": "text", "text": PHOTO_ONLY_TEXT}
    assert question["content"][1]["image_url"]["url"].endswith(base64.b64encode(photo).decode())
    assert kit.llm.requests[3]["messages"][-1] == {"role": "user", "content": FOLLOW_UP}
    # The exact-match rule covers the earlier photo too, not only one sent this turn.
    system = kit.llm.requests[3]["messages"][0]["content"]
    assert "For every photo of the shopper's you can see, this turn's or an earlier one" in system
    assert "When the shopper sent a photo this turn:" not in system
    assert (
        "When the shopper sent a photo this turn:" in kit.llm.requests[0]["messages"][0]["content"]
    )


def _many_photos_record(state, n: int, listings: int = 0) -> TurnRecord:
    """A record of search steps whose photo messages held `n` thumbnails, then a read step whose
    message held `listings` listing photos (the fixture's products, repeated when needed)."""
    from nackshop.agent.cards import card_from_record

    ids = [r.id for r in fixture_records("project-2020")][:8]
    chunks = [(ids[: min(8, n - start)], "thumb") for start in range(0, n, 8)]
    chunks += [(ids[: min(8, listings - start)], "listing") for start in range(0, listings, 8)]
    steps = []
    for number, (chunk, size) in enumerate(chunks):
        name = "search" if size == "thumb" else "get_products"
        steps.append(
            {
                "calls": [{"id": f"c{number}", "name": name, "arguments": "{}"}],
                "results": [
                    {"call_id": f"c{number}", "name": name, "content": "{}", "evidence": "exact"}
                ],
                "photos": CarriedPhotos(
                    photos=[CarriedPhoto(product_id=i, size=size, status="sent") for i in chunk]
                ).model_dump(),
            }
        )
    cards = [card_from_record(RECORDS[i], None) for i in ids]
    return TurnRecord(conversation_id=state.conversation_id, steps=steps, cards=cards)


def photo_texts(message: dict) -> list[str]:
    """A photo message's parts in order: each text, or "IMAGE"."""
    return [p.get("text", "IMAGE") for p in message["content"]]


def test_over_30_images_thumbnails_go_first_and_the_shoppers_photos_last():
    kit = make_kit([ScriptedReply(tool_calls=[search()]), ScriptedReply(content=TRIPLE_EIGHT)])
    with_photos(kit)
    state = ConversationState()
    old = _many_photos_record(state, 12, listings=4)
    new = _many_photos_record(state, 12, listings=4)
    shopper = fixture_image("project-2020", HELMET)
    messages = [
        ChatMessage(role="user", content="first"),
        ChatMessage(role="assistant", content="a1"),
        ChatMessage(role="user", content="second"),
        ChatMessage(role="assistant", content="a2"),
        ChatMessage(role="user", content=QUESTION),
    ]
    carried = Carried(records={1: old, 3: new}, photos={0: shopper})
    trace: list[dict] = []
    next_turn(kit, messages, state, carried=carried, photo=shopper, trace=trace)
    first, second = kit.llm.requests
    # 2 shopper photos + 2 x (12 thumbnails + 4 listing photos) = 34: the four oldest thumbnails
    # (the first record's) go, never fetched; the earlier shopper photo stays.
    assert images_in(first) == 30
    msgs = first["messages"]
    assert msgs[1]["content"][1]["type"] == "image_url"  # the earlier shopper photo
    [carried_note] = [r for r in trace if r["type"] == "carried"]
    assert carried_note["photos_attached"] == 29 and carried_note["photos_not_loaded"] == 4

    def record_photos(request, question: str, answer: str) -> list[list[str]]:
        """The photo messages re-fed between `question` and its `answer`."""
        msgs = request["messages"]

        def text(m):
            content = m.get("content")
            return content[0].get("text") if isinstance(content, list) else content

        q = next(i for i, m in enumerate(msgs) if m["role"] == "user" and text(m) == question)
        a = next(i for i, m in enumerate(msgs) if m["role"] == "assistant" and text(m) == answer)
        return [photo_texts(m) for m in msgs[q + 1 : a] if isinstance(m.get("content"), list)]

    old_first = record_photos(first, "first", "a1")
    assert [t.count(PHOTO_DROPPED) for t in old_first] == [4, 0, 0]
    # This turn's search adds 8 thumbnails: 8 more go, the first record's remaining thumbnails.
    assert images_in(second) == 30
    old_second = record_photos(second, "first", "a1")
    assert [t.count(PHOTO_DROPPED) for t in old_second] == [8, 4, 0]  # its listings stay
    assert old_second[2].count("IMAGE") == 4
    assert [t.count(PHOTO_DROPPED) for t in record_photos(second, "second", "a2")] == [0, 0, 0]
    assert second["messages"][1]["content"][1]["type"] == "image_url"
    drops = [r for r in trace if r["type"] == "photos_capped"]
    assert drops == [{"type": "photos_capped", "step": 1, "count": 8, "this_turn": 0}]


@pytest.mark.parametrize("count", [1, 8, 16, 20, 29, 30])
def test_earlier_images_under_the_cap_all_come_back(count):
    # Fewer earlier images than the room: every one is attached, none dropped (a measured run
    # once kept only the newest when the room was more than the count but under twice it).
    kit = make_kit([ScriptedReply(content="Glad to help!")])
    with_photos(kit)
    state = ConversationState()
    messages = [
        ChatMessage(role="user", content=QUESTION),
        ChatMessage(role="assistant", content="a1"),
        ChatMessage(role="user", content=FOLLOW_UP),
    ]
    trace: list[dict] = []
    record = _many_photos_record(state, count)
    next_turn(kit, messages, state, carried=Carried(records={1: record}), trace=trace)
    assert images_in(kit.llm.requests[0]) == count
    [note] = [r for r in trace if r["type"] == "carried"]
    assert (note["photos_attached"], note["photos_not_loaded"]) == (count, 0)
    assert not [r for r in trace if r["type"] == "photos_capped"]


def test_a_refused_request_drops_the_earlier_images_and_asks_again():
    kit = make_kit([ScriptedReply(content="Glad to help!")])
    with_photos(kit)
    state = ConversationState()
    record = _many_photos_record(state, 4)
    messages = [
        ChatMessage(role="user", content=QUESTION),
        ChatMessage(role="assistant", content="a1"),
        ChatMessage(role="user", content=FOLLOW_UP),
    ]

    class Refuses:
        def __init__(self, inner):
            self.inner, self.refused, self.chat, self.completions = inner, 0, self, self

        def create(self, **kwargs):
            if any(
                isinstance(m.get("content"), list)
                and any(p.get("type") == "image_url" for p in m["content"])
                for m in kwargs["messages"]
            ):
                self.refused += 1
                response = httpx.Response(413, request=httpx.Request("POST", "http://x"))
                raise openai.APIStatusError("too large", response=response, body=None)
            return self.inner.chat.completions.create(**kwargs)

    chat = Refuses(kit.services.chat)
    kit.services.chat = chat
    events = next_turn(kit, messages, state, carried=Carried(records={1: record}))
    assert chat.refused == 1 and of(events, "done")
    assert images_in(kit.llm.requests[0]) == 0


# --- the partner button ------------------------------------------------------------------------


def test_the_partner_buttons_state_carries_its_follow_ups_record_and_a_later_turn_re_feeds_it():
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[search()]),
            ScriptedReply(content=TRIPLE_EIGHT),
            # The partner button's follow-up: the search's listings are carried, so it reads only
            # the helmet's listing, then compares.
            ScriptedReply(tool_calls=[read(HELMET)]),
            ScriptedReply(content=f"We have it at $33.81.\n<sources>{HELMET}</sources>"),
            # A later chat turn reads nothing again.
            ScriptedReply(content=AGAIN),
        ],
        partner_search=fake_partner_search(),
    )
    _, answer, state = first_turn(kit)
    press = ChatMessage(role="user", content="", kind="partners")
    messages = [ChatMessage(role="user", content=QUESTION), answer, press]
    carried = carried_for(kit, messages, state)
    events = list(
        run_partner_button(
            messages,
            state=state,
            photo=None,
            services=kit.services,
            settings=kit.settings,
            carried=carried,
        )
    )
    followup = kit.llm.requests[2]
    assert PARTNER_FOLLOWUP_NOTE_CARRIED in followup["messages"][0]["content"]
    assert PARTNER_FOLLOWUP_NOTE not in followup["messages"][0]["content"]
    assert roles(followup)[:5] == ["system", "user", "assistant:search", "tool", "assistant"]
    [state_event] = of(events, "state")
    assert state_event.record is not None
    new_state = kit.services.signer.verify_state(state_event.state, max_bytes=10**7)
    pressed_answer = ChatMessage(
        role="assistant", content=text_of(events), record=state_event.record
    )
    later = [*messages, pressed_answer, ChatMessage(role="user", content=FOLLOW_UP)]
    carried_later = carried_for(kit, later, new_state)
    assert sorted(carried_later.records) == [1, 3]
    events = next_turn(kit, later, new_state, carried=carried_later)
    request = kit.llm.requests[4]
    assert roles(request) == [
        "system",
        "user",
        "assistant:search",
        "tool",
        "assistant",
        "user",
        "assistant:get_products",
        "tool",
        "assistant",
        "user",
    ]
    assert "Partner search 1" in request["messages"][0]["content"]  # the report rides in the state
    assert text_of(events) == "It is $33.81." and of(events, "citation")
