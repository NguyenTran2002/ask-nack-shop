"""Offline tests for example_photos.py: a fake client, temporary files, no network, no key.

usage: uv run pytest web/scripts/test_example_photos.py -q
"""

import base64
import importlib.util
import json
import os
import socket
from io import BytesIO
from pathlib import Path

import httpx2
import openai
import pytest
from openai.types import ImagesResponse
from PIL import Image

spec = importlib.util.spec_from_file_location(
    "example_photos", Path(__file__).with_name("example_photos.py")
)
ep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ep)

PRICE = 0.04
ENTRY = {"id": "cubby", "file": "cubby.jpg", "use": "test", "prompt": "a cubby"}
AD_LINE = '{"who": "ad", "usd": 1.5}\n'
REQUEST = httpx2.Request("POST", "https://api.openai.com/v1/images/generations")
USAGE = {
    "input_tokens": 453,
    "input_tokens_details": {"image_tokens": 0, "text_tokens": 453},
    "output_tokens": 1132,
    "total_tokens": 1585,
    "output_tokens_details": {"image_tokens": 1132, "text_tokens": 0},
}


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    """No sockets, no key, photos written under tmp_path."""

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(ep, "OUT_DIR", tmp_path / "out")


def png_b64() -> str:
    buffer = BytesIO()
    Image.new("RGB", (30, 20), (120, 160, 120)).save(buffer, "PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def response(b64: str | None = None, usage: dict | None = USAGE) -> ImagesResponse:
    return ImagesResponse.model_validate(
        {"created": 0, "data": [{"b64_json": b64 or png_b64()}], "usage": usage}
    )


def status_error(code: int) -> openai.APIStatusError:
    return openai.APIStatusError(
        "refused", response=httpx2.Response(code, request=REQUEST), body=None
    )


class FakeClient:
    """Stands in for OpenAI(): records each call and what the spend file held during it."""

    def __init__(self, outcome, spend_file: Path):
        self.outcome, self.spend_file = outcome, spend_file
        self.calls: list[dict] = []
        self.during: list[str] = []
        self.on_call = None
        self.images = self

    def generate(self, **kwargs):
        self.calls.append(kwargs)
        self.during.append(self.spend_file.read_text(encoding="utf-8"))
        if self.on_call:
            self.on_call()
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def make_args(spend_file: Path, **overrides):
    values = {
        "price_per_image": PRICE,
        "spend_file": spend_file,
        "cap": 50.0,
        "budget": 3.0,
        "model": "gpt-image-test",
        "size": "1536x1024",
        "quality": "medium",
    }
    values.update(overrides)
    return ep.argparse.Namespace(**values)


def lines(spend_file: Path) -> list[dict]:
    return [json.loads(line) for line in spend_file.read_text().splitlines() if line.strip()]


# 1. Non-finite, negative or non-numeric numbers fail closed.


@pytest.mark.parametrize(
    "bad",
    [
        '{"usd": NaN}',
        '{"usd": Infinity}',
        '{"usd": -Infinity}',
        '{"usd": -0.01}',
        '{"usd": "0.10"}',
        '{"usd": true}',
        '{"usd": null}',
        '{"who": "ad"}',
        '{"usd": 0.1, "call": 5}',
        '{"usd": 0.1, "call": ""}',
        "[0.1]",
        "not json",
    ],
)
def test_spent_stops_on_a_malformed_line(tmp_path, bad):
    spend_file = tmp_path / "spend.jsonl"
    spend_file.write_text(AD_LINE + bad + "\n")
    with pytest.raises(SystemExit) as stop:
        ep.spent(spend_file)
    assert f"{spend_file}:2:" in str(stop.value)


def test_spent_sums_every_line_and_this_scripts_own(tmp_path):
    spend_file = tmp_path / "spend.jsonl"
    spend_file.write_text(AD_LINE + "\n" + json.dumps({"who": ep.WHO, "usd": 0.25}) + "\n")
    assert ep.spent(spend_file) == (1.75, 0.25)


def row(status: str, usd: float = PRICE, call: str = "c1") -> str:
    return json.dumps({"who": ep.WHO, "call": call, "status": status, "usd": usd})


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([row("reserved")], PRICE),
        ([row("reserved"), row("done")], PRICE),
        ([row("reserved"), row("uncertain")], PRICE),
        ([row("reserved"), row("void", 0)], 0.0),
        ([row("reserved"), row("done"), row("void", 0)], PRICE),
        ([row("reserved", call="a"), row("reserved", call="b"), row("void", 0, call="a")], PRICE),
    ],
    ids=["reserved", "done", "uncertain", "void", "void-after-done", "void-cancels-its-own-call"],
)
def test_a_later_line_with_the_same_call_supersedes_its_reservation(tmp_path, rows, expected):
    spend_file = tmp_path / "spend.jsonl"
    spend_file.write_text(AD_LINE + "\n".join(rows) + "\n")
    total, mine = ep.spent(spend_file)
    assert round(total, 6) == round(1.5 + expected, 6) and round(mine, 6) == expected


@pytest.mark.parametrize("flag", ["--price-per-image", "--cap", "--budget"])
@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "0", "-1"])
def test_parse_args_wants_finite_numbers_above_zero(tmp_path, flag, value):
    argv = ["--price-per-image", "0.04", "--spend-file", str(tmp_path / "s.jsonl")]
    argv += [flag, value]
    with pytest.raises(SystemExit) as stop:
        ep.parse_args(argv)
    assert stop.value.code == 2


def test_refusal_refuses_nan_and_allows_landing_exactly_on_a_limit(tmp_path):
    args = make_args(tmp_path / "s.jsonl", budget=0.6)
    nan = float("nan")
    assert ep.refusal(nan, 0.0, PRICE, args)
    assert ep.refusal(0.0, nan, PRICE, args)
    assert ep.refusal(0.0, 0.0, nan, args)
    assert ep.refusal(49.96, 0.0, PRICE, args) is None
    assert ep.refusal(0.0, 0.3, 0.3, args) is None
    assert ep.refusal(49.97, 0.0, PRICE, args)
    assert ep.refusal(0.0, 0.3, 0.31, args)


# 2. Every call that may have been billed is counted; only a clean 4xx is voided.
# The file is append-only: whatever it held during the call is still its start afterwards.


def test_a_reservation_is_counted_during_the_call_then_completed(tmp_path):
    spend_file = tmp_path / "spend.jsonl"
    spend_file.write_text(AD_LINE)
    client = FakeClient(response(), spend_file)
    ep.generate([ENTRY], make_args(spend_file), client=client)
    during = [json.loads(line) for line in client.during[0].splitlines()]
    assert during[1]["status"] == "reserved" and during[1]["usd"] == PRICE
    assert spend_file.read_text().startswith(client.during[0])
    assert ep.spent(spend_file) == (1.5 + PRICE, PRICE)
    _, reserved, done = lines(spend_file)
    assert reserved == during[1]
    assert done["status"] == "done" and done["usage"] == USAGE and done["usd"] == PRICE
    assert done["output"].endswith("cubby.jpg") and done["call"] == reserved["call"]
    assert (tmp_path / "out" / "cubby.jpg").exists()


def test_an_interrupt_mid_call_keeps_the_reservation(tmp_path):
    spend_file = tmp_path / "spend.jsonl"
    client = FakeClient(KeyboardInterrupt(), spend_file)
    with pytest.raises(KeyboardInterrupt):
        ep.generate([ENTRY], make_args(spend_file), client=client)
    (line,) = lines(spend_file)
    assert line["status"] == "reserved" and line["usd"] == PRICE and line["output"] is None
    assert ep.spent(spend_file) == (PRICE, PRICE)


@pytest.mark.parametrize(
    "error",
    [
        openai.APITimeoutError(request=REQUEST),
        openai.APIConnectionError(request=REQUEST),
        status_error(408),
        status_error(409),
        status_error(500),
        status_error(503),
    ],
    ids=["timeout", "connection", "408", "409", "500", "503"],
)
def test_an_uncertain_failure_is_kept_at_the_price(tmp_path, error):
    spend_file = tmp_path / "spend.jsonl"
    spend_file.write_text(AD_LINE)
    client = FakeClient(error, spend_file)
    with pytest.raises(SystemExit):
        ep.generate([ENTRY], make_args(spend_file), client=client)
    assert spend_file.read_text().startswith(client.during[0])
    _, reserved, line = lines(spend_file)
    assert line["status"] == "uncertain" and line["usd"] == PRICE and line["output"] is None
    assert line["call"] == reserved["call"] and type(error).__name__ in line["error"]
    assert ep.spent(spend_file) == (1.5 + PRICE, PRICE)


@pytest.mark.parametrize("code", [400, 401, 403, 429])
def test_a_clean_4xx_refusal_voids_its_reservation(tmp_path, code):
    spend_file = tmp_path / "spend.jsonl"
    spend_file.write_text(AD_LINE)
    client = FakeClient(status_error(code), spend_file)
    with pytest.raises(SystemExit):
        ep.generate([ENTRY], make_args(spend_file), client=client)
    assert spend_file.read_text().startswith(client.during[0])
    _, reserved, void = lines(spend_file)
    assert reserved["status"] == "reserved" and reserved["usd"] == PRICE
    assert void["status"] == "void" and void["usd"] == 0 and void["call"] == reserved["call"]
    assert ep.spent(spend_file) == (1.5, 0.0)


def test_a_billed_image_that_fails_to_save_is_still_logged(tmp_path):
    spend_file = tmp_path / "spend.jsonl"
    client = FakeClient(response(b64="bm90IGFuIGltYWdl"), spend_file)
    with pytest.raises(Exception):  # noqa: B017 - Pillow's own error type is not the point
        ep.generate([ENTRY], make_args(spend_file), client=client)
    _, line = lines(spend_file)
    assert line["status"] == "done" and line["usd"] == PRICE
    assert line["usage"] == USAGE and line["output"] is None
    assert ep.spent(spend_file) == (PRICE, PRICE)


def test_every_append_is_fsynced_before_moving_on(tmp_path, monkeypatch):
    synced, real_fsync = [], os.fsync
    monkeypatch.setattr(ep.os, "fsync", lambda fd: (synced.append(fd), real_fsync(fd))[1])
    spend_file = tmp_path / "spend.jsonl"
    client = FakeClient(response(), spend_file)
    client.on_call = lambda: client.during.append(f"synced {len(synced)}")
    ep.generate([ENTRY], make_args(spend_file), client=client)
    assert client.during[1] == "synced 1"  # the reservation reached the disk before the call
    assert len(synced) == len(lines(spend_file)) == 2


def test_an_append_after_a_line_without_a_newline_starts_a_new_line(tmp_path):
    spend_file = tmp_path / "spend.jsonl"
    spend_file.write_text(AD_LINE.rstrip("\n"))
    ep.generate([ENTRY], make_args(spend_file), client=FakeClient(response(), spend_file))
    text = spend_file.read_text()
    assert text.startswith(AD_LINE) and text.endswith("\n") and "\n\n" not in text
    assert len(lines(spend_file)) == 3
    assert ep.spent(spend_file) == (1.5 + PRICE, PRICE)


def test_an_append_adds_no_blank_line(tmp_path):
    empty, ended = tmp_path / "empty.jsonl", tmp_path / "ended.jsonl"
    empty.write_text("")
    ended.write_text(AD_LINE)
    for spend_file in (empty, ended):
        ep.append_line(spend_file, {"usd": 0.0})
        assert not spend_file.read_text().startswith("\n")
        assert "\n\n" not in spend_file.read_text()


def test_the_real_client_never_retries(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-value-not-a-key")
    assert ep.make_client().max_retries == 0


def test_no_key_stops_before_anything(monkeypatch, tmp_path):
    spend_file = tmp_path / "spend.jsonl"
    with pytest.raises(SystemExit) as stop:
        ep.generate([ENTRY], make_args(spend_file))
    assert "OPENAI_API_KEY" in str(stop.value) and not spend_file.exists()


def test_the_cap_refuses_before_the_call(tmp_path):
    spend_file = tmp_path / "spend.jsonl"
    spend_file.write_text('{"who": "ad", "usd": 49.97}\n')
    client = FakeClient(response(), spend_file)
    with pytest.raises(SystemExit) as stop:
        ep.generate([ENTRY], make_args(spend_file), client=client)
    assert "cap" in str(stop.value) and client.calls == []


# 3. The spend file is opened, and reported, before the first call.


def test_a_new_spend_file_and_its_folder_are_created_and_reported(tmp_path, capsys):
    spend_file = tmp_path / "a" / "b" / "spend.jsonl"
    ep.generate([ENTRY], make_args(spend_file), client=FakeClient(response(), spend_file))
    printed = capsys.readouterr().out
    assert f"spend file: {spend_file.resolve()} (new)" in printed
    assert "spent so far: $0.0000" in printed


def test_an_existing_spend_file_is_reported_with_its_total(tmp_path, capsys):
    spend_file = tmp_path / "spend.jsonl"
    spend_file.write_text(AD_LINE)
    ep.generate([ENTRY], make_args(spend_file), client=FakeClient(response(), spend_file))
    printed = capsys.readouterr().out
    assert f"spend file: {spend_file.resolve()} (existing)" in printed
    assert "spent so far: $1.5000" in printed


def test_a_spend_file_that_cannot_be_created_stops_before_any_call(tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("")
    spend_file = blocker / "spend.jsonl"
    client = FakeClient(response(), tmp_path / "unused")
    with pytest.raises(SystemExit) as stop:
        ep.generate([ENTRY], make_args(spend_file), client=client)
    assert "spend file" in str(stop.value) and client.calls == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write a read-only file")
def test_a_read_only_spend_file_stops_before_any_call(tmp_path):
    spend_file = tmp_path / "spend.jsonl"
    spend_file.write_text(AD_LINE)
    spend_file.chmod(0o444)
    client = FakeClient(response(), spend_file)
    with pytest.raises(SystemExit) as stop:
        ep.generate([ENTRY], make_args(spend_file), client=client)
    assert "spend file" in str(stop.value) and client.calls == []


# 4. Key scrubbing and the price check.


def test_scrub_hides_the_literal_key_and_key_shapes(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "plain-secret-value-123")
    text = ep.scrub("bad key plain-secret-value-123, also sk-proj-abc*****xyz.")
    assert "plain-secret-value-123" not in text and "sk-proj-abc" not in text


def test_a_token_cost_above_the_price_warns_but_does_not_fail(tmp_path, capsys):
    spend_file = tmp_path / "spend.jsonl"
    args = make_args(spend_file, price_per_image=0.01)
    ep.generate([ENTRY], args, client=FakeClient(response(), spend_file))
    assert "warning" in capsys.readouterr().err
    assert lines(spend_file)[-1]["status"] == "done"


def test_no_warning_when_the_price_covers_the_tokens(tmp_path, capsys):
    spend_file = tmp_path / "spend.jsonl"
    ep.generate([ENTRY], make_args(spend_file), client=FakeClient(response(), spend_file))
    assert "warning" not in capsys.readouterr().err
    assert round(ep.token_cost(USAGE), 6) == 0.036225
