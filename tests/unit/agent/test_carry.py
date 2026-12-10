"""Unit tests of carried tool results (decision drafted as F77): signing a turn record, the turn
window, the request's image cap, rebuilding a photo message, the recorder, carried evidence, the
prompt's carried variant, and a request that carries nothing building what it built before."""

import base64
import json
import logging
import zlib
from dataclasses import replace
from decimal import Decimal

import pytest
from pydantic import ValidationError

from nackshop.agent import prompts
from nackshop.agent.carry import (
    CARRIED_UNSENT_LIMIT,
    CARRIED_UNSENT_REFUSED,
    PHOTO_DROPPED,
    SHOPPER_PHOTO_DROPPED,
    Carried,
    RequestImages,
    TurnRecorder,
    _photo_message,
    add_to_evidence,
    record_chars,
    verified_records,
    window_start,
    within_budget,
)
from nackshop.agent.checks import NumberClaim
from nackshop.agent.evidence import TurnEvidence
from nackshop.agent.photos import (
    LISTING_HAS_NONE,
    NOT_LOADED,
    PHOTOS_INTRO,
    PhotoRequest,
    photo_message,
)
from nackshop.agent.state import ConversationState, StateError, StateSigner, _b64
from nackshop.agent.tools import ToolCall, error_outcome
from nackshop.contracts.cards import ProductCard
from nackshop.contracts.chat import ChatMessage
from nackshop.contracts.records import CarriedPhoto, CarriedPhotos, TurnRecord
from nackshop.testing.services import make_settings

SIGNER = StateSigner(b"0123456789abcdef-unit")
CONVO = "a" * 32
CARD = ProductCard(
    product_id="B01MYTOKV8",
    source="project-2020",
    title="Triple Eight helmet",
    price_low=33.81,
    price_high=33.81,
    listed_year=2020,
    image_url="https://images-na.ssl-images-amazon.com/images/I/x.jpg",
)


def record(conversation_id: str = CONVO, content: str = '{"price":33.81}') -> TurnRecord:
    return TurnRecord(
        conversation_id=conversation_id,
        steps=[
            {
                "calls": [
                    {"id": "c1", "name": "get_products", "arguments": '{"ids":["B01MYTOKV8"]}'}
                ],
                "results": [
                    {
                        "call_id": "c1",
                        "name": "get_products",
                        "content": content,
                        "evidence": "exact",
                        "citable": {"B01MYTOKV8": "project-2020"},
                    }
                ],
            }
        ],
        cards=[CARD],
    )


# --- signing -----------------------------------------------------------------------------------


def test_a_record_verifies_as_signed_and_is_compressed():
    rec = record(content=json.dumps({"hits": ["x" * 40] * 200}))
    token = SIGNER.sign_record(rec)
    assert SIGNER.verify_record(token, max_bytes=10**6, conversation_id=CONVO) == rec
    assert len(token) < len(rec.model_dump_json()) / 4


@pytest.mark.parametrize(
    "tamper",
    [
        lambda t: t[:5] + ("A" if t[5] != "A" else "B") + t[6:],  # the payload
        lambda t: t[:-3] + ("A" if t[-3] != "A" else "B") + t[-2:],  # the signature
        lambda t: t.replace(".", ""),
        lambda t: t + ".x",
        lambda t: "",
    ],
    ids=["payload", "signature", "no-dot", "two-dots", "empty"],
)
def test_a_tampered_record_never_verifies(tamper):
    token = SIGNER.sign_record(record())
    with pytest.raises(StateError):
        SIGNER.verify_record(tamper(token), max_bytes=10**6, conversation_id=CONVO)


def test_a_record_of_another_conversation_or_secret_or_kind_never_verifies():
    token = SIGNER.sign_record(record())
    with pytest.raises(StateError, match="another conversation"):
        SIGNER.verify_record(token, max_bytes=10**6, conversation_id="b" * 32)
    with pytest.raises(StateError, match="signature"):
        StateSigner(b"another-secret-0123").verify_record(
            token, max_bytes=10**6, conversation_id=CONVO
        )
    # A state token is signed under another domain: never a record, and the other way round.
    state_token = SIGNER.sign_state(ConversationState(conversation_id=CONVO))
    with pytest.raises(StateError):
        SIGNER.verify_record(state_token, max_bytes=10**6, conversation_id=CONVO)
    with pytest.raises(StateError):
        SIGNER.verify_state(token, max_bytes=10**6)


def test_a_record_too_long_or_not_a_record_never_verifies():
    token = SIGNER.sign_record(record())
    with pytest.raises(StateError, match="too large"):
        SIGNER.verify_record(token, max_bytes=len(token) - 1, conversation_id=CONVO)
    # Signed with the right key and domain, but not a compressed record.
    for raw in (b"not zlib", zlib.compress(b'{"v": 2}')):
        payload = _b64(raw)
        sig = _b64(SIGNER._mac(b"nackshop/turn-record/v1\n", payload.encode()))
        with pytest.raises(StateError, match="payload"):
            SIGNER.verify_record(f"{payload}.{sig}", max_bytes=10**6, conversation_id=CONVO)


# --- the window --------------------------------------------------------------------------------


def chat(n_turns: int) -> list[ChatMessage]:
    out = []
    for i in range(n_turns):
        out += [
            ChatMessage(role="user", content=f"q{i}"),
            ChatMessage(role="assistant", content=f"a{i}"),
        ]
    return [*out, ChatMessage(role="user", content="now")]


def test_the_window_is_the_last_n_earlier_turns():
    assert window_start(chat(12), 10) == 4  # q2 starts the last ten
    assert window_start(chat(3), 10) == 0
    assert window_start(chat(3), 0) == 6
    assert window_start([ChatMessage(role="user", content="only")], 10) == 0


def test_verified_records_keep_the_window_and_drop_what_fails(caplog):
    settings = make_settings(carried_turns=2)
    signer = StateSigner(settings.state_secret.get_secret_value().encode())
    messages = chat(4)
    good = signer.sign_record(record())
    for i in (1, 3, 5, 7):
        messages[i] = messages[i].model_copy(update={"record": good})
    messages[7] = messages[7].model_copy(update={"record": good[:-2] + "zz"})
    with caplog.at_level(logging.INFO):
        records, dropped = verified_records(
            messages, signer=signer, settings=settings, conversation_id=CONVO
        )
    assert list(records) == [5] and dropped == 3  # two outside the window, one tampered
    assert "didn't verify" in caplog.text and "outside the last 2 turns" in caplog.text


# --- the image cap -----------------------------------------------------------------------------


def image(tag: str) -> dict:
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{tag}"}}


def products(*items: tuple[str, str]) -> dict:
    """A photo message: (product ID, "thumb" or "listing") each with its label and image."""
    content = [{"type": "text", "text": PHOTOS_INTRO}]
    for product_id, size in items:
        label = "listing photo" if size == "listing" else "search hit, small"
        content += [{"type": "text", "text": f"{product_id} ({label}):"}, image(product_id)]
    return {"role": "user", "content": content}


def shopper(tag: str) -> dict:
    return {"role": "user", "content": [{"type": "text", "text": "q"}, image(tag)]}


def attached(convo: list[dict]) -> list[str]:
    """The tags of the images still attached, in order."""
    return [
        p["image_url"]["url"].rsplit(",", 1)[1]
        for m in convo
        if isinstance(m.get("content"), list)
        for p in m["content"]
        if p.get("type") == "image_url"
    ]


def test_over_the_cap_thumbnails_go_first_then_listings_then_the_shoppers_photos():
    convo = [
        {"role": "system", "content": "s"},
        shopper("S_old"),
        products(("T1", "thumb"), ("L1", "listing"), ("T2", "thumb")),
        {"role": "assistant", "content": "a"},
        shopper("S_now"),  # this turn's message (turn_start = 4)
        products(("T3", "thumb"), ("L2", "listing")),
    ]
    images = RequestImages(convo, 4, cap=7)
    assert images.carried == 4
    assert images.fit() == (0, 0)  # 7 images: at the cap
    convo.append(products(("T4", "thumb")))
    # Earlier turns' thumbnails go first, oldest first; this turn's within the kind go after.
    assert images.fit() == (1, 0) and attached(convo)[:3] == ["S_old", "L1", "T2"]
    images._cap = 4
    # Then this turn's thumbnails, before any listing photo or shopper photo (the limit is never
    # under this turn's own count: 4 here).
    assert images.fit() == (3, 2)
    assert attached(convo) == ["S_old", "L1", "S_now", "L2"]
    images._cap = 2
    # Then listing photos (the earlier turn's first), and only then the shopper's photos.
    assert images.fit() == (2, 1) and attached(convo) == ["S_old", "S_now"]
    images._cap = 1
    assert images.fit() == (1, 0) and attached(convo) == ["S_now"]
    # A dropped image keeps its label and says it is no longer attached.
    texts = [p.get("text") for p in convo[2]["content"]]
    assert texts == [
        PHOTOS_INTRO,
        "T1 (search hit, small):",
        PHOTO_DROPPED,
        "L1 (listing photo):",
        PHOTO_DROPPED,
        "T2 (search hit, small):",
        PHOTO_DROPPED,
    ]
    assert convo[1]["content"][1] == {"type": "text", "text": SHOPPER_PHOTO_DROPPED}


def test_this_turns_own_images_alone_never_trigger_the_cap_and_a_refusal_drops_only_earlier_ones():
    own = [products(*((f"T{i}", "thumb") for i in range(31))), shopper("S_now")]
    convo = [{"role": "system", "content": "s"}, *own]
    images = RequestImages(convo, 1, cap=30)
    assert images.fit() == (0, 0) and len(attached(convo)) == 32  # F61's 31 + the photo
    # With an earlier shopper photo the limit stays this turn's count (32), and the one image
    # over it is a thumbnail, this turn's: the shopper's photos go last.
    convo.insert(1, shopper("S_old"))
    images = RequestImages(convo, 2, cap=30)
    assert images.fit() == (1, 1)
    assert attached(convo)[:2] == ["S_old", "T1"] and len(attached(convo)) == 32
    convo.insert(1, products(("E1", "listing")))
    images = RequestImages(convo, 3, cap=30)
    assert images.drop_carried() == 2 and attached(convo)[0] == "T1"
    assert len(attached(convo)) == 31


def test_a_rebuilt_photo_message_is_the_one_its_turn_built():
    photo = b"\xff\xd8jpeg"
    plan = [
        PhotoRequest("B1", "u1", "listing"),
        PhotoRequest("B2", "u2", "thumb"),
        PhotoRequest("B3", "u3", "thumb"),
        PhotoRequest("B4", "u4", "thumb"),
    ]
    loaded = [photo, LISTING_HAS_NONE, NOT_LOADED, photo]
    original = photo_message(plan, loaded, ["B9"])
    carried = CarriedPhotos(
        photos=[
            CarriedPhoto(product_id="B1", size="listing", status="sent"),
            CarriedPhoto(product_id="B2", size="thumb", status="none"),
            CarriedPhoto(product_id="B3", size="thumb", status="not_loaded"),
            CarriedPhoto(product_id="B4", size="thumb", status="sent"),
        ],
        unsent=["B9"],
    )
    rebuilt = _photo_message(carried, {0: photo, 3: photo})
    # Image for image and label for label; only the note speaks of that turn, not "this turn".
    assert rebuilt["content"][:-1] == original["content"][:-1]
    assert original["content"][-1]["text"].endswith("past the store's photo limit for this turn.")
    assert rebuilt["content"][-1]["text"] == CARRIED_UNSENT_LIMIT.format(ids="B9")
    # A photo past the room, or one the cap dropped in its own turn, keeps its label and says it
    # is no longer attached.
    dropped = _photo_message(carried, {0: None, 3: photo})
    assert dropped["content"][2] == {"type": "text", "text": PHOTO_DROPPED}
    capped = carried.model_copy(deep=True)
    capped.photos[3].status = "dropped"
    assert _photo_message(capped, {0: photo, 3: photo})["content"][-2] == {
        "type": "text",
        "text": PHOTO_DROPPED,
    }
    # After a refusal the message was the note alone, said of that turn.
    refused = CarriedPhotos(unsent=["B1", "B2"], refused=True)
    note = _photo_message(refused, {})
    assert note == {"role": "user", "content": CARRIED_UNSENT_REFUSED.format(ids="B1, B2")}
    assert "this turn" not in note["content"] and "this turn" not in rebuilt["content"][-1]["text"]


# --- the recorder ------------------------------------------------------------------------------


def test_the_recorder_keeps_what_the_model_saw_and_a_refused_photo_message_as_its_note():
    recorder = TurnRecorder()
    assert recorder.build(CONVO, []) is None  # no tool step, no record
    assistant = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "search", "arguments": "{}"}}
        ],
    }
    recorder.start_step(assistant)
    recorder.add_result(ToolCall("c1", "search", "{}"), error_outcome("store down"))
    message = photo_message([PhotoRequest("B1", "u", "thumb")], [b"x"], [])
    recorder.add_photos(message, [PhotoRequest("B1", "u", "thumb")], [b"x"], [], refused=False)
    kept = recorder.build(CONVO, [assistant, message])
    assert kept.steps[0].results[0].evidence == "none" and kept.steps[0].results[0].citable == {}
    assert kept.steps[0].photos.photos[0].status == "sent"
    replaced = recorder.build(CONVO, [assistant, {"role": "user", "content": "note"}])
    assert replaced.steps[0].photos == CarriedPhotos(unsent=["B1"], refused=True)


def test_a_recorder_failure_is_logged_and_the_turn_sends_no_record(caplog):
    recorder = TurnRecorder()
    recorder.start_step({"role": "assistant", "content": None, "tool_calls": []})
    outcome = error_outcome("x")
    bogus = replace(outcome, is_error=False, citable={"B1": "not-a-catalog"})
    recorder.add_result(ToolCall("c1", "search", "{}"), bogus)
    assert recorder.broken and "could not note a step" in caplog.text
    recorder.add_result(ToolCall("c2", "search", "{}"), outcome)  # ignored once broken
    assert recorder.build(CONVO, []) is None


def test_a_photo_the_cap_dropped_in_its_own_turn_is_recorded_as_dropped():
    recorder = TurnRecorder()
    call = {"id": "c1", "type": "function", "function": {"name": "search", "arguments": "{}"}}
    assistant = {"role": "assistant", "content": None, "tool_calls": [call]}
    recorder.start_step(assistant)
    plan = [PhotoRequest("B1", "u", "thumb"), PhotoRequest("B2", "u", "thumb")]
    loaded = [LISTING_HAS_NONE, b"x"]  # parts: intro, B1 label, B2 label, B2 image
    message = photo_message(plan, loaded, [])
    recorder.add_photos(message, plan, loaded, [], refused=False)
    message["content"][3] = {"type": "text", "text": PHOTO_DROPPED}  # the cap took it out
    record = recorder.build(CONVO, [assistant, message])
    assert [p.status for p in record.steps[0].photos.photos] == ["none", "dropped"]


# --- the re-fed text budget --------------------------------------------------------------------


def test_the_budget_drops_the_oldest_records_whole():
    small, big = record(content="x" * 100), record(content="y" * 1000)
    carried = Carried(records={1: big, 3: small, 5: small}, photos={0: b"jpeg"})
    each = {index: record_chars(r) for index, r in carried.records.items()}
    kept, chars, dropped = within_budget(carried, each[3] + each[5])
    assert sorted(kept.records) == [3, 5] and dropped == 1 and chars == each[3] + each[5]
    assert kept.photos == carried.photos
    same, chars, dropped = within_budget(carried, 10**6)
    assert same is carried and dropped == 0 and chars == sum(each.values())
    none, chars, dropped = within_budget(carried, 0)
    assert none.records == {} and dropped == 3 and chars == 0


def test_a_repeated_record_is_carried_once():
    settings = make_settings()
    signer = StateSigner(settings.state_secret.get_secret_value().encode())
    token = signer.sign_record(record())
    messages = chat(3)
    for i in (1, 3, 5):
        messages[i] = messages[i].model_copy(update={"record": token})
    records, dropped = verified_records(
        messages, signer=signer, settings=settings, conversation_id=CONVO
    )
    assert list(records) == [1] and dropped == 2


# --- evidence ----------------------------------------------------------------------------------


def claim(value: str) -> NumberClaim:
    raw = f"${value}"
    return NumberClaim(
        raw=raw, value=Decimal(value), kind="money", decimals=2, start=0, end=len(raw)
    )


@pytest.mark.parametrize(
    ("kind", "exact", "approximate"),
    [("exact", True, False), ("approximate", False, True), ("none", False, False)],
)
def test_a_carried_result_counts_as_its_own_turn_counted_it(kind, exact, approximate):
    evidence = TurnEvidence(shopper_texts=[], partner_reports=[])
    evidence.add_carried(
        '{"price":33.81}', kind, {"B01MYTOKV8": "project-2020"}, {"B01MYTOKV8": CARD}
    )
    assert evidence.pool.supports(claim("33.81")) is exact
    assert evidence.pool.supports_approximately(claim("33.81")) is approximate
    assert evidence.citable == {"B01MYTOKV8": "project-2020"}
    assert evidence.cards == {"B01MYTOKV8": CARD}
    assert evidence.in_cart == set() and evidence.order_refusal(["extended-2023"], 5)


def test_a_carried_calculation_is_settled_after_its_steps_other_results_and_never_over_the_cart():
    def step(*results):
        calls = [{"id": r["call_id"], "name": r["name"], "arguments": "{}"} for r in results]
        return {"calls": calls, "results": list(results)}

    calc = {
        "call_id": "c1",
        "name": "calculate",
        "content": '{"op":"product","values":[33.81,2.0],"result":67.62}',
        "evidence": "exact",
    }
    read = {
        "call_id": "c2",
        "name": "get_products",
        "content": '{"price":33.81}',
        "evidence": "exact",
    }
    cart = {
        "call_id": "c2",
        "name": "cart_add",
        "content": '{"total":"$33.81"}',
        "evidence": "exact",
    }
    for second, counts in ((read, True), (cart, False)):
        rec = TurnRecord(conversation_id=CONVO, steps=[step(calc, second)], cards=[CARD])
        evidence = TurnEvidence(shopper_texts=["two of them?"], partner_reports=[])
        add_to_evidence(evidence, Carried(records={1: rec}))
        assert evidence.pool.supports(claim("67.62")) is counts


def test_a_carried_partner_report_keeps_its_converted_amounts_approximate():
    evidence = TurnEvidence(shopper_texts=[], partner_reports=[])
    evidence.add_carried('{"price":"€30.00","usd":"≈USD 33.33"}', "partner", {}, {})
    assert evidence.pool.supports(claim("30.00"))
    assert not evidence.pool.supports(claim("33.33"))


def test_a_citable_id_without_its_card_is_not_citable():
    evidence = TurnEvidence(shopper_texts=[], partner_reports=[])
    evidence.add_carried("{}", "exact", {"B000000000": "project-2020"}, {})
    assert evidence.citable == {}


# --- the prompt and the messages ---------------------------------------------------------------


def test_nothing_carried_builds_exactly_the_messages_and_prompt_as_before():
    messages = [
        ChatMessage(role="user", content="q"),
        ChatMessage(role="assistant", content="a", citations=["B01MYTOKV8"]),
        ChatMessage(role="user", content=""),
    ]
    state = ConversationState()
    for photos in (False, True):
        before = prompts.build_messages(messages, state, b"jpeg", product_photos=photos)
        after = prompts.build_messages(
            messages, state, b"jpeg", product_photos=photos, refed={}, earlier_photos={}
        )
        assert after == before
        assert prompts.static_prompt(partners_on=False, photos=photos) == prompts.static_prompt(
            partners_on=False, photos=photos, carried=False
        )


@pytest.mark.parametrize("photos", [False, True])
def test_the_carried_prompt_changes_only_its_edited_lines(photos):
    plain = prompts.static_prompt(partners_on=True, photos=photos)
    carried = prompts.static_prompt(partners_on=True, photos=photos, carried=True)
    for _, old, new in prompts._CARRY_EDITS:
        assert plain.count(old) == 1 and new in carried
        assert carried.count(old) == (1 if old in new else 0)
    restored = carried
    for _, old, new in prompts._CARRY_EDITS:
        restored = restored.replace(new, old)
    assert restored == plain


@pytest.mark.parametrize("photos", [False, True])
def test_the_carried_prompt_says_earlier_results_count_wherever_it_names_this_turns(photos):
    # Every line naming "this turn's results" also names the earlier turns' when carried, so the
    # model never reads a carried listing again just to cite it; the plain prompt is untouched.
    carried = prompts.static_prompt(partners_on=False, photos=photos, carried=True)
    plain = prompts.static_prompt(partners_on=False, photos=photos)
    for line in (
        "take that from its listing in this turn's results or the earlier turns' results above.",
        "only from what your tools return during this turn and from the earlier turns' results",
        "no result of this turn, or of the earlier turns above, states.",
        "comes from its listing in this turn's tool results or the earlier turns' results above",
        "are the listings in this turn's results or the earlier turns' results above, each",
        "against this turn's tool results and the earlier turns' results above",
        "Cite only IDs from this turn's tool results or the earlier turns' results above.",
    ):
        assert line in carried and line not in plain
    assert "earlier turns' results above" not in plain


def test_the_partner_follow_up_reads_again_only_what_is_not_carried():
    assert "read them again with get_products" in prompts.PARTNER_FOLLOWUP_NOTE
    assert "read them again" not in prompts.PARTNER_FOLLOWUP_NOTE_CARRIED
    assert "only one whose listing isn't there" in prompts.PARTNER_FOLLOWUP_NOTE_CARRIED
    messages = [
        ChatMessage(role="user", content="q"),
        ChatMessage(role="assistant", content="a"),
        ChatMessage(role="user", content="", kind="partners"),
    ]
    state = ConversationState()
    plain = prompts.build_messages(messages, state, None)[0]["content"]
    carried = prompts.build_messages(messages, state, None, refed={1: []})[0]["content"]
    assert plain.endswith(prompts.PARTNER_FOLLOWUP_NOTE)
    assert carried.endswith(prompts.PARTNER_FOLLOWUP_NOTE_CARRIED)


def test_an_earlier_photo_goes_on_its_typed_question_and_refed_messages_before_their_answer():
    messages = [
        ChatMessage(role="user", content="what is this?"),
        ChatMessage(role="assistant", content="a helmet"),
        ChatMessage(role="user", content="price?"),
    ]
    refed = [
        {"role": "assistant", "content": None, "tool_calls": []},
        {"role": "tool", "tool_call_id": "c", "content": "{}"},
    ]
    convo = prompts.build_messages(
        messages, ConversationState(), None, refed={1: refed}, earlier_photos={0: b"jpeg"}
    )
    assert [m["role"] for m in convo] == [
        "system",
        "user",
        "assistant",
        "tool",
        "assistant",
        "user",
    ]
    assert convo[1]["content"][0] == {"type": "text", "text": "what is this?"}
    assert convo[1]["content"][1]["image_url"]["url"].endswith(base64.b64encode(b"jpeg").decode())
    assert convo[2:4] == refed and convo[4] == {"role": "assistant", "content": "a helmet"}


# --- the contract ------------------------------------------------------------------------------


def test_a_record_rides_only_on_an_answer_and_a_photo_only_on_a_typed_question():
    ChatMessage(role="assistant", content="a", record="r.s")
    ChatMessage(role="user", content="q", photo="AAAA")
    for bad in (
        {"role": "user", "content": "q", "record": "r.s"},
        {"role": "assistant", "content": "a", "photo": "AAAA"},
        {"role": "user", "content": "", "kind": "partners", "photo": "AAAA"},
        {"role": "assistant", "content": "a", "record": ""},
    ):
        with pytest.raises(ValidationError):
            ChatMessage(**bad)
