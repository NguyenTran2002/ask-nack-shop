"""Carried tool results through the API (decision drafted as F77): a turn's record comes back on
its answer and is re-fed, verified in admission against the state's conversation; a record or an
earlier photo that fails is dropped, never the request; the limits hold ten earlier turns; and the
trace keeps counts and sizes, never a record or a photo."""

import base64
import hashlib
import io
import json
import logging

from PIL import Image

from nackshop.api.sse import parse_sse
from nackshop.testing.fixtures import fixture_image
from nackshop.testing.llm import ScriptedReply
from nackshop.testing.services import make_kit, make_settings
from tests.acceptance.api.conftest import refused, types

QUESTION = "Do you have a skateboard helmet?"
HELMET = "B01MYTOKV8"
TRIPLE_EIGHT = f"The Triple Eight helmet is $33.81.\n<sources>{HELMET}</sources>"
AGAIN = f"It is $33.81.\n<sources>{HELMET}</sources>"


def first(api, **body):
    """Turn 1 through the API: the answer message as the web client keeps it, and the token."""
    resp = api.chat(QUESTION, **body)
    events = parse_sse(resp.text)
    [state] = [e for e in events if e.type == "state"]
    answer = {
        "role": "assistant",
        "content": "".join(e.delta for e in events if e.type == "text"),
        "citations": [e.product_id for e in events if e.type == "citation"],
    }
    if state.record:
        answer["record"] = state.record
    return answer, state.state


def helmet_kit(*later, settings=None):
    return make_kit(
        [
            ScriptedReply(tool_calls=[("get_products", {"ids": [HELMET]})]),
            ScriptedReply(content=TRIPLE_EIGHT),
            *later,
        ],
        settings=settings,
    )


def post(api, messages, **body):
    return api.client.post("/api/chat", json={"messages": messages, **body})


def roles(request) -> list[str]:
    return [m["role"] for m in request["messages"]]


def test_a_record_comes_back_on_its_answer_and_is_re_fed(serve):
    api = serve(helmet_kit(ScriptedReply(content=AGAIN)))
    answer, token = first(api)
    assert "record" in answer
    resp = post(
        api,
        [
            {"role": "user", "content": QUESTION},
            answer,
            {"role": "user", "content": "And the price?"},
        ],
        state=token,
    )
    events = parse_sse(resp.text)
    assert types(events) == ["text", "citation", "state", "done"]  # read nothing again
    request = api.kit.llm.requests[2]
    assert roles(request) == ["system", "user", "assistant", "tool", "assistant", "user"]
    [doc] = [d for d in api.traces.docs if d["turn"] == "text"][-1:]
    assert doc["carried"] == {
        "records": 1,
        "records_dropped": 0,
        "record_bytes": len(answer["record"]),
        "photos": [],
        "photos_dropped": 0,
    }
    assert answer["record"] not in json.dumps(doc, default=str)
    assert all("record" not in m for m in doc["messages"])


def test_a_tampered_record_is_dropped_and_the_turn_goes_on(serve, caplog):
    api = serve(helmet_kit(ScriptedReply(content="Happy to help!")))
    answer, token = first(api)
    answer["record"] = "x" + answer["record"][1:]
    with caplog.at_level(logging.WARNING):
        resp = post(
            api,
            [{"role": "user", "content": QUESTION}, answer, {"role": "user", "content": "thanks"}],
            state=token,
        )
    assert resp.status_code == 200 and types(parse_sse(resp.text))[-1] == "done"
    assert roles(api.kit.llm.requests[2]) == ["system", "user", "assistant", "user"]
    assert "didn't verify" in caplog.text
    assert api.traces.docs[-1]["carried"]["records_dropped"] == 1


def test_a_new_conversation_drops_the_old_conversations_records(serve):
    # After an order the web client starts over with no state: an old record can't follow.
    api = serve(helmet_kit(ScriptedReply(content="Happy to help!")))
    answer, _ = first(api)
    post(
        api, [{"role": "user", "content": QUESTION}, answer, {"role": "user", "content": "thanks"}]
    )
    assert roles(api.kit.llm.requests[2]) == ["system", "user", "assistant", "user"]
    assert api.traces.docs[-1]["carried"]["records_dropped"] == 1


def photo_b64() -> str:
    return base64.b64encode(fixture_image("project-2020", HELMET)).decode()


def test_an_earlier_photo_goes_back_on_its_question_and_is_hashed_never_logged(serve):
    api = serve(helmet_kit(ScriptedReply(content="Happy to help!")))
    photo = photo_b64()
    answer, token = first(api, photo=photo)
    messages = [
        {"role": "user", "content": QUESTION, "photo": photo},
        answer,
        {"role": "user", "content": "thanks"},
    ]
    resp = post(api, messages, state=token)
    assert resp.status_code == 200
    question = api.kit.llm.requests[2]["messages"][1]
    assert question["content"][0] == {"type": "text", "text": QUESTION}
    assert question["content"][1]["type"] == "image_url"
    doc = api.traces.docs[-1]
    [kept] = doc["carried"]["photos"]
    assert kept["sha256"] == hashlib.sha256(base64.b64decode(photo)).hexdigest()
    assert photo not in json.dumps(doc, default=str)


def test_an_earlier_photo_that_cant_be_used_is_dropped_never_the_request(serve):
    api = serve(helmet_kit(ScriptedReply(content="Happy to help!")))
    answer, token = first(api)
    messages = [
        {"role": "user", "content": QUESTION, "photo": "bm90IGFuIGltYWdl"},
        answer,
        {"role": "user", "content": "thanks"},
    ]
    resp = post(api, messages, state=token)
    assert resp.status_code == 200
    assert api.kit.llm.requests[2]["messages"][1] == {"role": "user", "content": QUESTION}
    assert api.traces.docs[-1]["carried"]["photos_dropped"] == 1


def test_a_record_on_a_question_or_a_photo_on_an_answer_is_a_bad_request(serve):
    api = serve(make_kit())
    for message in (
        {"role": "user", "content": "q", "record": "r.s"},
        {"role": "assistant", "content": "a", "photo": photo_b64()},
    ):
        refused(post(api, [message, {"role": "user", "content": "q"}]), 400, "bad_request")
    # This turn's photo comes in `photo`, never on its own message.
    refused(post(api, [{"role": "user", "content": "q", "photo": photo_b64()}]), 400, "bad_request")
    assert api.kit.llm.requests == []


def test_ten_earlier_turns_fit_and_an_eleventh_is_too_long(serve):
    api = serve(make_kit([ScriptedReply(content="Hi!")]))
    pairs = [
        m
        for i in range(10)
        for m in ({"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": f"a{i}"})
    ]
    assert post(api, [*pairs, {"role": "user", "content": "now"}]).status_code == 200
    eleven = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}, *pairs]
    refused(post(api, [*eleven, {"role": "user", "content": "now"}]), 413, "too_long")


def distinct(kit, answer: dict, token: str, n: int) -> list[str]:
    """`n` different signed records of this conversation: the answer's, its first call renamed."""
    state = kit.services.signer.verify_state(token, max_bytes=10**7)
    record = kit.services.signer.verify_record(
        answer["record"], max_bytes=10**6, conversation_id=state.conversation_id
    )
    tokens = []
    for i in range(n):
        copy = record.model_copy(deep=True)
        copy.steps[0].calls[0].id = copy.steps[0].results[0].call_id = f"turn{i}"
        tokens.append(kit.services.signer.sign_record(copy))
    return tokens


def test_only_the_last_ten_turns_records_are_re_fed_and_a_repeat_counts_once(serve):
    kit = helmet_kit(ScriptedReply(content="Happy to help!"), ScriptedReply(content="Hi!"))
    api = serve(kit)
    answer, token = first(api)
    records = distinct(kit, answer, token, 10)
    pairs = [
        m
        for i in range(10)
        for m in (
            {"role": "user", "content": f"q{i}"},
            {**answer, "content": f"a{i}", "record": records[i]},
        )
    ]
    resp = post(api, [*pairs, {"role": "user", "content": "now"}], state=token)
    assert resp.status_code == 200
    assert api.traces.docs[-1]["carried"]["records"] == 10
    # One record on every answer: re-fed once, the repeats dropped.
    same = [{**m, "record": answer["record"]} if m["role"] == "assistant" else m for m in pairs]
    post(api, [*same, {"role": "user", "content": "now"}], state=token)
    carried = api.traces.docs[-1]["carried"]
    assert (carried["records"], carried["records_dropped"]) == (1, 9)
    settings = make_settings(carried_turns=3)
    kit3 = helmet_kit(ScriptedReply(content="Happy to help!"), settings=settings)
    api3 = serve(kit3)
    answer3, token3 = first(api3)
    records3 = distinct(kit3, answer3, token3, 5)
    pairs3 = [
        m
        for i in range(5)
        for m in (
            {"role": "user", "content": f"q{i}"},
            {**answer3, "content": f"a{i}", "record": records3[i]},
        )
    ]
    post(api3, [*pairs3, {"role": "user", "content": "now"}], state=token3)
    carried = api3.traces.docs[-1]["carried"]
    assert (carried["records"], carried["records_dropped"]) == (3, 2)


def web_photo(seed: int) -> str:
    """A photo as the web prepares one: 1,024 x 768, JPEG at quality 90, noisy enough to weigh what
    a real photo weighs."""
    image = Image.effect_noise((1024, 768), 40 + seed).convert("RGB")
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=90)
    return base64.b64encode(out.getvalue()).decode()


def test_a_full_window_with_a_photo_and_a_record_on_every_turn_fits_the_body_limit(serve):
    # Ten earlier turns, each with a photo prepared as the web prepares it and a large record,
    # plus this turn's photo: under `max_request_bytes`.
    kit = helmet_kit(ScriptedReply(content="Happy to help!"))
    api = serve(kit)
    answer, token = first(api)
    photos = [web_photo(i) for i in range(11)]
    pairs = [
        m
        for i in range(10)
        for m in (
            {"role": "user", "content": "q" * 2000, "photo": photos[i]},
            {**answer, "content": "a" * 1800},
        )
    ]
    body = {
        "messages": [*pairs, {"role": "user", "content": "now"}],
        "state": token,
        "photo": photos[10],
    }
    size = len(json.dumps(body))
    assert size < kit.settings.max_request_bytes
    resp = api.client.post("/api/chat", json=body)
    assert resp.status_code == 200 and types(parse_sse(resp.text))[-1] == "done"
    assert len(api.traces.docs[-1]["carried"]["photos"]) == 10


def test_a_partners_press_may_send_its_questions_photo_once_on_the_question(serve):
    from nackshop.testing.services import fake_partner_search

    search = fake_partner_search()
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("get_products", {"ids": [HELMET]})]),
            ScriptedReply(content=TRIPLE_EIGHT),
            ScriptedReply(content=f"We have it at $33.81.\n<sources>{HELMET}</sources>"),
            ScriptedReply(content=f"We have it at $33.81.\n<sources>{HELMET}</sources>"),
        ],
        partner_search=search,
    )
    api = serve(kit)
    photo = photo_b64()
    answer, token = first(api, photo=photo)
    press = {"role": "user", "content": "", "kind": "partners"}
    body = {
        "messages": [{"role": "user", "content": QUESTION, "photo": photo}, answer, press],
        "state": token,
    }
    resp = api.client.post("/api/partners", json=body)
    assert resp.status_code == 200 and types(parse_sse(resp.text))[-1] == "done"
    # The search got the photo from the question, and the follow-up sees it there.
    [call] = search.calls
    assert call["image"] is not None and call["question"] == QUESTION
    question = kit.llm.requests[2]["messages"][1]
    assert question["content"][1]["type"] == "image_url"
    assert json.dumps(body).count(photo) == 1
    # A photo-only question works the same way.
    blank = {"role": "user", "content": "", "photo": photo}
    resp = api.client.post("/api/partners", json={**body, "messages": [blank, answer, press]})
    assert resp.status_code == 200 and search.calls[-1]["image"] is not None
