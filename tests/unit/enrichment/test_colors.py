"""The color pass, offline: a local fake client stands in for Roar's server."""

import base64
import io
import json
import logging
import threading
from datetime import UTC, datetime
from pathlib import Path

import httpx
import openai
import pytest
from openai.types.chat import ChatCompletion, ChatCompletionMessage
from openai.types.chat.chat_completion import Choice
from PIL import Image

from nackshop.contracts.colors import COLORS, ColorRecord
from nackshop.enrichment import colors
from nackshop.enrichment.colors import (
    FEW_SHOT_EXAMPLES,
    PROMPT_VERSION,
    PROMPTS,
    SYSTEM_PROMPT,
    SYSTEM_PROMPT_V1,
    SYSTEM_PROMPT_V2,
    ColorPassError,
    build_messages,
    classify,
    parse_answer,
    prompt_version,
    response_schema,
    run_color_pass,
)

MODEL = "fake-vision-1"


def answer(primary, secondary=None) -> str:
    return json.dumps({"color_primary": primary, "color_secondary": secondary})


def completion(content: str | None, finish_reason: str = "stop") -> ChatCompletion:
    return ChatCompletion(
        id="fake",
        object="chat.completion",
        created=0,
        model=MODEL,
        choices=[
            Choice(
                index=0,
                finish_reason=finish_reason,
                message=ChatCompletionMessage(role="assistant", content=content),
            )
        ],
    )


class FakeClient:
    """`.chat.completions.create(**kwargs)` answers from a script (cycled) and records kwargs."""

    def __init__(self, *replies: str | tuple[str | None, str]):
        self.replies = list(replies)
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        self.chat = self
        self.completions = self

    def create(self, **kwargs) -> ChatCompletion:
        with self._lock:
            reply = self.replies[len(self.requests) % len(self.replies)]
            self.requests.append(kwargs)
        content, finish = reply if isinstance(reply, tuple) else (reply, "stop")
        return completion(content, finish)


def jpeg(color: str = "red") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, format="JPEG")
    return buf.getvalue()


def catalog_files(tmp_path: Path, ids: list[str], *, photos: list[str] | None = None):
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "product_id,source_row,main_image_url\n"
        + "".join(f"{pid},{i},https://example.test/{pid}.jpg\n" for i, pid in enumerate(ids))
    )
    images = tmp_path / "images"
    images.mkdir()
    for pid in ids if photos is None else photos:
        # The run sends the file's bytes as they are; a product's ID as its "photo" lets a fake
        # client tell products apart.
        (images / f"{pid}.jpg").write_bytes(pid.encode())
    return manifest, images, tmp_path / "out" / "colors.jsonl"


REQUEST = httpx.Request("POST", "http://roar.test/v1/chat/completions")
RED = answer("red")


def timeout() -> openai.APITimeoutError:
    return openai.APITimeoutError(request=REQUEST)


def status(code: int) -> openai.APIStatusError:
    error = openai.AuthenticationError if code == 401 else openai.APIStatusError
    if code >= 500:
        error = openai.InternalServerError
    return error(f"HTTP {code}", response=httpx.Response(code, request=REQUEST), body=None)


def product_of(request: dict) -> str:
    url = request["messages"][-1]["content"][1]["image_url"]["url"]
    return base64.b64decode(url.split(",", 1)[1]).decode()


class ByProduct:
    """A fake client scripted per product: each product's replies are used in order (an exception
    is raised, a string is the answer's content), then `default` for every later request."""

    def __init__(self, script: dict[str, list] | None = None, default=RED):
        self.script = {pid: list(replies) for pid, replies in (script or {}).items()}
        self.default = default
        self.asked: list[str] = []
        self._lock = threading.Lock()
        self.chat = self
        self.completions = self

    def create(self, **kwargs) -> ChatCompletion:
        product_id = product_of(kwargs)
        with self._lock:
            self.asked.append(product_id)
            queue = self.script.get(product_id)
            reply = queue.pop(0) if queue else self.default
        if isinstance(reply, BaseException):
            raise reply
        return completion(reply)

    def count(self, product_id: str) -> int:
        return self.asked.count(product_id)


@pytest.fixture
def waits(monkeypatch) -> list[float]:
    """The run's pauses before retries, recorded instead of slept."""
    seen: list[float] = []
    monkeypatch.setattr(colors, "_wait", lambda seconds, stop: seen.append(seconds))
    return seen


def rows(out: Path) -> list[ColorRecord]:
    return [ColorRecord.model_validate_json(line) for line in out.read_text().splitlines()]


def run(manifest, images, out, client, **kwargs) -> None:
    run_color_pass(
        manifest,
        images,
        out,
        catalog="project-2020",
        model=MODEL,
        few_shot=False,
        client=client,
        **kwargs,
    )


# --- the schema and the answer --------------------------------------------------------------


def test_schema_lists_the_sixteen_colors_and_null_for_both_fields():
    schema = response_schema()
    assert schema["required"] == ["color_primary", "color_secondary"]
    assert schema["additionalProperties"] is False
    for name in ("color_primary", "color_secondary"):
        assert schema["properties"][name]["enum"] == [*COLORS, None]


def test_schema_rejects_teal():
    assert "teal" not in response_schema()["properties"]["color_primary"]["enum"]
    with pytest.raises(ColorPassError):
        parse_answer(answer("teal"))
    with pytest.raises(ColorPassError):
        parse_answer(answer("blue", "teal"))
    jsonschema = pytest.importorskip("jsonschema")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"color_primary": "teal", "color_secondary": None}, response_schema())
    jsonschema.validate({"color_primary": "blue", "color_secondary": None}, response_schema())


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not json",
        '{"color_primary": "red"}',
        '{"color_primary": "red", "color_secondary": null, "x": 1}',
    ],
)
def test_answers_outside_the_schema_are_rejected(content):
    with pytest.raises(ColorPassError):
        parse_answer(content)


def test_a_null_primary_forces_a_null_secondary():
    assert parse_answer(answer(None, "red")) == (None, None)


@pytest.mark.parametrize(
    ("primary", "secondary", "expected"),
    [
        ("black", "white", ("black", "white")),
        ("red", "red", ("red", None)),
        ("multicolor", "blue", ("multicolor", None)),
        ("white", "multicolor", ("white", None)),
        ("clear", None, ("clear", None)),
    ],
)
def test_answers_are_normalized_to_the_prompt_rules(primary, secondary, expected):
    assert parse_answer(answer(primary, secondary)) == expected


# --- classify -------------------------------------------------------------------------------


def test_classify_sends_one_photo_with_thinking_off_and_the_strict_schema():
    client = FakeClient(answer("blue", "white"))
    assert classify(jpeg(), client, model=MODEL, few_shot=False) == ("blue", "white")
    (request,) = client.requests
    assert request["model"] == MODEL
    assert request["reasoning_effort"] == "none"
    assert request["max_tokens"] == colors.MAX_TOKENS
    assert "extra_body" not in request
    assert request["response_format"]["json_schema"]["strict"] is True
    assert request["response_format"]["json_schema"]["schema"] == response_schema()
    system, user = request["messages"]
    assert system == {"role": "system", "content": SYSTEM_PROMPT}
    assert user["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_thinking_is_opt_in_with_a_budget_and_a_hard_stop():
    client = FakeClient(answer("red"))
    assert classify(jpeg(), client, model=MODEL, few_shot=False, thinking=True) == ("red", None)
    (request,) = client.requests
    assert "reasoning_effort" not in request
    assert request["extra_body"] == {"thinking_budget_tokens": colors.THINKING_BUDGET_TOKENS}
    assert request["max_tokens"] == colors.THINKING_MAX_TOKENS > colors.THINKING_BUDGET_TOKENS


# --- prompt versions --------------------------------------------------------------------------


def test_the_current_prompt_is_v2_zero_shot_and_v1_stays_reproducible():
    assert PROMPT_VERSION == "colors-v2"
    assert SYSTEM_PROMPT == PROMPTS["colors-v2"] == SYSTEM_PROMPT_V2
    assert PROMPTS["colors-v1"] == SYSTEM_PROMPT_V1 != SYSTEM_PROMPT_V2
    assert prompt_version(few_shot=False) == "colors-v2-zero-shot"
    assert prompt_version(few_shot=False, prompt="colors-v1") == "colors-v1-zero-shot"
    assert prompt_version(few_shot=True) == "colors-v2-few-shot"
    assert prompt_version(few_shot=False, thinking=True) == "colors-v2-zero-shot-thinking"
    assert build_messages(jpeg(), few_shot=False)[0]["content"] == SYSTEM_PROMPT_V2
    v1 = build_messages(jpeg(), few_shot=False, prompt="colors-v1")
    assert v1[0]["content"] == SYSTEM_PROMPT_V1


def test_an_unknown_prompt_version_is_refused():
    with pytest.raises(ValueError, match="unknown prompt"):
        build_messages(jpeg(), few_shot=False, prompt="colors-v9")
    with pytest.raises(ValueError, match="unknown prompt"):
        prompt_version(few_shot=False, prompt="colors-v9")


@pytest.mark.parametrize(
    "rule",
    [
        "roughly a fifth",  # secondary threshold
        "about half of the product",  # multicolor by coverage
        "Two-tone products are not multicolor",
        "steel, chrome and aluminum finishes are silver",
        "in a blister pack, through a window box",  # judge the item inside
        "closed, opaque box",
        "A white backdrop is not the product's color",
    ],
)
def test_the_v2_prompt_states_the_labeling_guide(rule):
    assert rule in SYSTEM_PROMPT_V2
    assert all(color in SYSTEM_PROMPT_V2 for color in COLORS)


def test_classify_retries_once_after_a_bad_answer():
    client = FakeClient(answer("teal"), answer("green"))
    assert classify(jpeg(), client, model=MODEL, few_shot=False) == ("green", None)
    assert len(client.requests) == 2


def test_classify_gives_up_after_two_bad_answers():
    client = FakeClient(answer("teal"), (None, "length"))
    with pytest.raises(ColorPassError):
        classify(jpeg(), client, model=MODEL, few_shot=False)
    assert len(client.requests) == 2


def test_classify_returns_null_for_both_when_the_model_cant_tell():
    client = FakeClient(answer(None, "red"))
    assert classify(jpeg(), client, model=MODEL, few_shot=False) == (None, None)


def test_few_shot_puts_the_examples_between_the_system_message_and_the_photo(tmp_path, monkeypatch):
    examples = tmp_path / "images" / "project"
    examples.mkdir(parents=True)
    for pid, _, _ in FEW_SHOT_EXAMPLES:
        (examples / f"{pid}.jpg").write_bytes(jpeg("blue"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))

    zero = build_messages(jpeg(), few_shot=False)
    few = build_messages(jpeg(), few_shot=True)

    assert len(zero) == 2
    assert len(few) == 2 + 2 * len(FEW_SHOT_EXAMPLES)
    assert few[0] == zero[0] and few[-1] == zero[-1]
    shots = few[1:-1]
    assert [m["role"] for m in shots] == ["user", "assistant"] * len(FEW_SHOT_EXAMPLES)
    for (_, primary, secondary), reply in zip(FEW_SHOT_EXAMPLES, shots[1::2], strict=True):
        assert parse_answer(reply["content"]) == (primary, secondary)


def test_few_shot_examples_cover_the_edge_cases_and_are_valid_answers():
    ids = [pid for pid, _, _ in FEW_SHOT_EXAMPLES]
    assert 4 <= len(ids) <= 6 and len(set(ids)) == len(ids)
    answers = [(p, s) for _, p, s in FEW_SHOT_EXAMPLES]
    assert all(parse_answer(answer(p, s)) == (p, s) for p, s in answers)
    primaries = {p for p, _ in answers}
    assert {"multicolor", "clear", "gold", None} <= primaries
    assert any(s is not None for _, s in answers)  # a two-tone example


# --- run_color_pass -------------------------------------------------------------------------


def test_rows_validate_and_carry_the_model_and_prompt_version(tmp_path):
    manifest, images, out = catalog_files(tmp_path, ["B000000003", "B000000001", "B000000002"])
    run(manifest, images, out, FakeClient(answer("red", "white")))

    records = rows(out)
    assert [r.product_id for r in records] == ["B000000001", "B000000002", "B000000003"]
    for record in records:
        assert (record.color_primary, record.color_secondary) == ("red", "white")
        assert record.model == MODEL
        assert PROMPT_VERSION in record.prompt_version
        assert record.prompt_version == prompt_version(few_shot=False)
        assert record.created_at.tzinfo is not None


def test_resume_skips_ids_already_in_the_output(tmp_path):
    ids = ["B000000001", "B000000002", "B000000003"]
    manifest, images, out = catalog_files(tmp_path, ids)
    out.parent.mkdir(parents=True)
    earlier = ColorRecord(
        product_id="B000000002",
        color_primary="gold",
        color_secondary=None,
        model=MODEL,
        prompt_version=prompt_version(few_shot=False),
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    out.write_text(earlier.model_dump_json() + "\n" + '{"product_id": "B0000000')  # cut off

    client = FakeClient(answer("blue"))
    run(manifest, images, out, client)

    assert len(client.requests) == 2  # B000000002 was already done
    records = {r.product_id: r for r in rows(out)}
    assert sorted(records) == ids
    assert records["B000000002"] == earlier

    again = FakeClient(answer("blue"))
    run(manifest, images, out, again)
    assert again.requests == []


def test_the_run_stamps_the_chosen_prompt_and_thinking(tmp_path):
    manifest, images, out = catalog_files(tmp_path, ["B000000001"])
    client = FakeClient(answer("green"))
    run(manifest, images, out, client, prompt="colors-v1")
    (record,) = rows(out)
    assert record.prompt_version == "colors-v1-zero-shot"
    assert client.requests[0]["messages"][0]["content"] == SYSTEM_PROMPT_V1

    other = tmp_path / "out" / "thinking.jsonl"
    thinking = FakeClient(answer("green"))
    run(manifest, images, other, thinking, thinking=True)
    (record,) = rows(other)
    assert record.prompt_version == "colors-v2-zero-shot-thinking"
    assert "extra_body" in thinking.requests[0]


def test_resume_refuses_to_mix_models_or_prompt_versions(tmp_path):
    manifest, images, out = catalog_files(tmp_path, ["B000000001", "B000000002"])
    run(manifest, images, out, FakeClient(answer("red")), limit=1)
    before = out.read_text()

    for model, few_shot in [(MODEL, True), ("another-model", False)]:  # v2 zero-shot was written
        client = FakeClient(answer("red"))
        with pytest.raises(ValueError, match="new file"):
            run_color_pass(
                manifest,
                images,
                out,
                catalog="project-2020",
                model=model,
                few_shot=few_shot,
                client=client,
            )
        assert client.requests == []
    assert out.read_text() == before


def test_products_without_a_photo_are_skipped(tmp_path):
    manifest, images, out = catalog_files(
        tmp_path, ["B000000001", "B000000002"], photos=["B000000002"]
    )
    client = FakeClient(answer("black"))
    run(manifest, images, out, client)
    assert [r.product_id for r in rows(out)] == ["B000000002"]
    assert len(client.requests) == 1


def test_limit_and_ids_choose_what_runs(tmp_path):
    ids = [f"B00000000{i}" for i in range(1, 6)]
    manifest, images, out = catalog_files(tmp_path, ids)
    run(manifest, images, out, FakeClient(answer("pink")), limit=2)
    assert [r.product_id for r in rows(out)] == ids[:2]

    run(manifest, images, out, FakeClient(answer("pink")), ids=["B000000005", "B000000001"])
    assert [r.product_id for r in rows(out)] == [*ids[:2], "B000000005"]


def test_a_product_without_a_valid_answer_gets_no_row(tmp_path):
    manifest, images, out = catalog_files(tmp_path, ["B000000001"])
    run(manifest, images, out, FakeClient(answer("teal")))
    assert out.read_text() == ""


def test_more_than_two_workers_is_refused(tmp_path):
    manifest, images, out = catalog_files(tmp_path, ["B000000001"])
    with pytest.raises(ValueError):
        run(manifest, images, out, FakeClient(answer("red")), workers=3)


def test_without_a_client_or_a_key_the_run_refuses_to_start(tmp_path):
    manifest, images, out = catalog_files(tmp_path, ["B000000001"])
    with pytest.raises(colors.ServerUnavailable):
        run_color_pass(manifest, images, out, catalog="project-2020", model=MODEL, few_shot=False)


# --- failures during a run (no real waiting: the `waits` fixture records the pauses) -----------

IDS = [f"B00000000{i}" for i in range(1, 6)]


def test_a_timeout_then_success_is_retried_after_a_pause(tmp_path, waits, caplog):
    manifest, images, out = catalog_files(tmp_path, IDS)
    client = ByProduct({"B000000002": [timeout(), openai.APIConnectionError(request=REQUEST)]})
    with caplog.at_level(logging.WARNING, logger=colors.__name__):
        run(manifest, images, out, client)

    assert [r.product_id for r in rows(out)] == IDS  # nothing lost
    assert client.count("B000000002") == 3
    assert waits == list(colors.CONNECTION_RETRY_DELAYS_S[:2])
    retries = [r.getMessage() for r in caplog.records if "retrying" in r.getMessage()]
    assert retries == [
        "B000000002: APITimeoutError on try 1; waiting 5 s, then retrying",
        "B000000002: APIConnectionError on try 2; waiting 15 s, then retrying",
    ]


def test_a_timeout_that_never_heals_stops_the_run_and_keeps_the_rows(tmp_path, waits):
    manifest, images, out = catalog_files(tmp_path, IDS)
    client = ByProduct({"B000000003": [timeout()] * 10})
    with pytest.raises(colors.ServerUnavailable, match="re-run the same command to resume"):
        run(manifest, images, out, client, workers=1)

    assert [r.product_id for r in rows(out)] == IDS[:2]  # written before the stop, intact
    assert client.count("B000000003") == len(colors.CONNECTION_RETRY_DELAYS_S) + 1
    assert waits == list(colors.CONNECTION_RETRY_DELAYS_S)
    assert "B000000004" not in client.asked  # nothing after the stop


def test_a_bad_key_stops_the_run_without_retrying(tmp_path, waits):
    manifest, images, out = catalog_files(tmp_path, IDS)
    client = ByProduct({"B000000001": [status(401)]})
    with pytest.raises(colors.ServerUnavailable, match="refused the key"):
        run(manifest, images, out, client, workers=1)
    assert client.asked == ["B000000001"] and waits == []


def test_a_server_error_skips_one_product_and_the_run_continues(tmp_path, waits):
    manifest, images, out = catalog_files(tmp_path, IDS)
    client = ByProduct({"B000000002": [status(500), status(503)]})
    run(manifest, images, out, client)

    assert [r.product_id for r in rows(out)] == [p for p in IDS if p != "B000000002"]
    assert client.count("B000000002") == 2  # one retry, then the product fails (no row)
    assert waits == [colors.SERVER_ERROR_RETRY_DELAY_S]


def test_a_server_error_then_an_answer_gets_the_row(tmp_path, waits):
    manifest, images, out = catalog_files(tmp_path, IDS)
    client = ByProduct({"B000000004": [status(502), answer("blue", "white")]})
    run(manifest, images, out, client)
    records = {r.product_id: r for r in rows(out)}
    assert sorted(records) == IDS
    assert (records["B000000004"].color_primary, records["B000000004"].color_secondary) == (
        "blue",
        "white",
    )


def test_a_client_error_is_not_retried(waits):
    client = ByProduct(default=status(413))  # the photo is too large: asking again can't help
    with pytest.raises(openai.APIStatusError):
        classify(b"x", client, model=MODEL, few_shot=False)
    assert client.asked == ["x"] and waits == []


def test_an_unexpected_error_fails_only_that_product(tmp_path, waits):
    manifest, images, out = catalog_files(tmp_path, IDS)
    client = ByProduct({"B000000003": [ValueError("something odd")]})
    run(manifest, images, out, client)
    assert [r.product_id for r in rows(out)] == [p for p in IDS if p != "B000000003"]


def test_twenty_failures_in_a_row_stop_the_run(tmp_path, waits):
    ids = [f"B0000000{i:02d}" for i in range(1, 31)]
    manifest, images, out = catalog_files(tmp_path, ids)
    client = ByProduct({pid: [answer("red")] for pid in ids[:3]}, default="not json")
    with pytest.raises(colors.ServerUnavailable, match="20 failures in a row"):
        run(manifest, images, out, client, workers=1)

    assert [r.product_id for r in rows(out)] == ids[:3]
    assert len(set(client.asked)) == 3 + colors.MAX_CONSECUTIVE_FAILURES  # stopped right there


def test_resume_after_an_aborted_run_sorts_and_never_duplicates(tmp_path, waits):
    ids = list(reversed(IDS))  # manifest order is not sorted order
    manifest, images, out = catalog_files(tmp_path, ids)
    first = ByProduct({"B000000003": [timeout()] * 10}, default=answer("green"))
    with pytest.raises(colors.ServerUnavailable):
        run(manifest, images, out, first, workers=1)
    aborted = out.read_text().splitlines()
    assert [json.loads(line)["product_id"] for line in aborted] == ["B000000005", "B000000004"]

    second = ByProduct(default=answer("blue"))
    run(manifest, images, out, second)

    assert sorted(second.asked) == ["B000000001", "B000000002", "B000000003"]
    records = rows(out)
    assert [r.product_id for r in records] == IDS  # sorted, one row each
    assert [r.model_dump_json() for r in records[3:]] == sorted(aborted)  # kept as written
