"""Unit tests for the text-query generator: a scripted client, no key, no network, no cost."""

import io
import json
from types import SimpleNamespace

import httpx
import openai
import pytest
from PIL import Image

from nackshop.retrieval import textqueries
from nackshop.retrieval.textqueries import (
    QueryError,
    ask,
    done_ids,
    encode_photo,
    generate,
    parse_answer,
)

GOOD = json.dumps({"query": "red ceramic mug with a handle", "shows_product": True})
NO_PRODUCT = json.dumps({"query": "", "shows_product": False})
REQUEST = httpx.Request("POST", "https://example.invalid/v1/chat/completions")


def _status_error(code: int) -> openai.APIStatusError:
    response = httpx.Response(code, request=REQUEST)
    cls = {429: openai.RateLimitError, 401: openai.AuthenticationError}.get(
        code, openai.InternalServerError
    )
    return cls(f"http {code}", response=response, body=None)


def _completion(content: str, finish: str = "stop", **usage):
    usage = {"prompt_tokens": 1000, "completion_tokens": 20, **usage}
    message = SimpleNamespace(content=content)
    return SimpleNamespace(
        choices=[SimpleNamespace(finish_reason=finish, message=message)],
        usage=SimpleNamespace(**usage),
    )


class Script:
    """A chat client that plays each step in order: a reply (text) or an exception to raise.
    One worker only, so the order is the order of the calls."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.requests: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step if not isinstance(step, str) else _completion(step)


def _jpeg(size=(64, 64)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (30, 120, 200)).save(buffer, "JPEG")
    return buffer.getvalue()


def _photos(tmp_path, *ids):
    folder = tmp_path / "photos"
    folder.mkdir(exist_ok=True)
    for pid in ids:
        (folder / f"{pid}.jpg").write_bytes(_jpeg())
    return {pid: folder / f"{pid}.jpg" for pid in ids}


def test_a_good_answer_is_parsed_and_spaces_are_tidied():
    answer = parse_answer(json.dumps({"query": "  blue   toy  car ", "shows_product": True}))

    assert (answer.query, answer.shows_product) == ("blue toy car", True)


def test_a_photo_without_the_product_gets_an_empty_query():
    answer = parse_answer(json.dumps({"query": "size chart", "shows_product": False}))

    assert (answer.query, answer.shows_product) == ("", False)


@pytest.mark.parametrize(
    "content",
    [None, "", "not json", "[]", '{"query": "x"}', '{"query": 3, "shows_product": true}',
     '{"query": "", "shows_product": true}', '{"query": "x", "shows_product": "yes"}'],
)  # fmt: skip
def test_an_unusable_answer_is_an_error(content):
    with pytest.raises(QueryError):
        parse_answer(content)


def test_photos_are_shrunk_and_sent_as_a_jpeg_data_url():
    url = encode_photo(_jpeg((3000, 1500)))

    assert url.startswith("data:image/jpeg;base64,")
    import base64

    image = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert max(image.size) == textqueries.MAX_SIDE


def test_the_request_asks_for_json_with_no_thinking_and_carries_the_routing():
    client = Script(GOOD)

    answer, used = ask(
        client, _jpeg(), model="m", routing={"zdr": True}, prices=(0.06, 0.36), sleep=lambda s: None
    )

    (request,) = client.requests
    assert answer.query == "red ceramic mug with a handle"
    assert request["model"] == "m" and request["temperature"] == 0
    assert request["reasoning_effort"] == "none" and request["max_tokens"] == 200
    assert request["response_format"]["json_schema"]["strict"] is True
    assert request["extra_body"] == {"provider": {"zdr": True}}
    content = request["messages"][0]["content"]
    assert [part["type"] for part in content] == ["text", "image_url"]
    assert used["prompt_tokens"] == 1000 and used["completion_tokens"] == 20
    assert used["cost_usd"] == pytest.approx((1000 * 0.06 + 20 * 0.36) / 1e6)


def test_a_cost_reported_by_the_provider_wins_over_the_list_price():
    client = Script(_completion(GOOD, cost=0.0042))

    _, used = ask(client, _jpeg(), model="m", prices=(0.06, 0.36), sleep=lambda s: None)

    assert used["cost_usd"] == 0.0042


def test_rate_limits_and_dropped_connections_are_retried_with_growing_waits():
    sleeps: list[float] = []
    client = Script(
        _status_error(429), openai.APIConnectionError(request=REQUEST), _status_error(500), GOOD
    )

    answer, _ = ask(client, _jpeg(), model="m", sleep=sleeps.append)

    assert answer.shows_product and len(client.requests) == 4
    assert sleeps == sorted(sleeps) and len(set(sleeps)) == 3


def test_a_wrong_key_is_not_retried():
    client = Script(_status_error(401), GOOD)

    with pytest.raises(openai.AuthenticationError):
        ask(client, _jpeg(), model="m", sleep=lambda s: None)
    assert len(client.requests) == 1


def test_an_unusable_answer_is_asked_again_once_then_fails():
    ok = Script("garbage", GOOD)
    assert ask(ok, _jpeg(), model="m", sleep=lambda s: None)[0].shows_product
    bad = Script("garbage", _completion(GOOD, finish="length"))

    with pytest.raises(QueryError):
        ask(bad, _jpeg(), model="m", sleep=lambda s: None)


def test_generate_writes_one_line_per_photo_and_a_rerun_skips_them(tmp_path):
    photos = _photos(tmp_path, "a", "b", "c")
    out = tmp_path / "out" / "queries.jsonl"
    first = generate(
        {k: photos[k] for k in ("a", "b")},
        Script(GOOD, NO_PRODUCT),
        model="m",
        out=out,
        workers=1,
        prices=(0.06, 0.36),
        sleep=lambda s: None,
    )
    second_client = Script(GOOD)

    second = generate(photos, second_client, model="m", out=out, workers=1, sleep=lambda s: None)

    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert (first.written, first.skipped, second.written, second.skipped) == (2, 0, 1, 2)
    assert [r["id"] for r in rows] == ["a", "b", "c"]
    assert [r["shows_product"] for r in rows] == [True, False, True]
    assert all(r["model"] == "m" and r["prompt"] == textqueries.PROMPT_VERSION for r in rows)
    assert len(second_client.requests) == 1 and done_ids(out) == {"a", "b", "c"}
    assert first.cost_usd == pytest.approx(2 * (1000 * 0.06 + 20 * 0.36) / 1e6)


def test_a_photo_that_fails_is_left_out_so_a_later_run_retries_it(tmp_path):
    photos = _photos(tmp_path, "a", "b")
    out = tmp_path / "queries.jsonl"
    summary = generate(
        photos,
        Script("bad", "bad", GOOD),  # "a" fails after its two tries; "b" works
        model="m",
        out=out,
        workers=1,
        sleep=lambda s: None,
    )

    assert (summary.written, summary.failed, summary.stopped) == (1, 1, None)
    assert done_ids(out) == {"b"}


def test_the_run_stops_after_repeated_hard_failures(tmp_path):
    photos = _photos(tmp_path, *"abcdef")
    client = Script(*[_status_error(401)] * 6)

    summary = generate(
        photos, client, model="m", out=tmp_path / "q.jsonl", workers=1, sleep=lambda s: None
    )

    assert summary.stopped == "3 failures in a row"
    assert summary.written == 0 and len(client.requests) == 3


def test_the_run_stops_at_the_cost_cap_and_keeps_what_it_wrote(tmp_path):
    photos = _photos(tmp_path, *"abcd")
    client = Script(*[_completion(GOOD, cost=0.5)] * 4)
    out = tmp_path / "q.jsonl"

    summary = generate(
        photos, client, model="m", out=out, workers=1, max_cost_usd=1.0, sleep=lambda s: None
    )

    assert summary.stopped is not None and "cost cap" in summary.stopped
    assert summary.written == 2 and done_ids(out) == {"a", "b"}
