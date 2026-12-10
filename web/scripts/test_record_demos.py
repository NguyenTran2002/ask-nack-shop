"""Offline tests for record_demos.py: a fake opener stands in for the API, no network, no key.

usage: uv run pytest web/scripts/test_record_demos.py -q
"""

import base64
import importlib.util
import json
import socket
import urllib.error
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

spec = importlib.util.spec_from_file_location(
    "record_demos", Path(__file__).with_name("record_demos.py")
)
rd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rd)

EMPTY = '{ "recorded_on": null, "recordings": [] }\n'


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    """No sockets; the recordings file and the public photos live under tmp_path."""

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    out = tmp_path / "recordings.json"
    out.write_text(EMPTY)
    monkeypatch.setattr(rd, "OUT", out)
    public = tmp_path / "public"
    (public / "examples").mkdir(parents=True)
    Image.new("RGB", (1600, 1200), (180, 150, 110)).save(public / "examples" / "cubby.jpg")
    monkeypatch.setattr(rd, "PUBLIC", public)


class FakeResponse:
    def __init__(self, body: bytes, content_type: str = "text/event-stream"):
        self.lines = BytesIO(body).readlines()
        self.headers = {"content-type": content_type}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self.lines)


def sse(events: list[dict]) -> bytes:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode()


def turn_events(n: int, *, cite: list[str] | None = None, error: bool = False) -> list[dict]:
    """A finished turn: a step, the answer in two pieces, citations, the signed state, done."""
    if error:
        return [
            {"type": "step", "label": "Searching"},
            {"type": "error", "code": "internal", "message": "x"},
        ]
    events = [
        {"type": "step", "label": "Searching the store"},
        {"type": "text", "delta": f"Answer {n}, "},
        {"type": "text", "delta": "in two pieces."},
    ]
    events += [{"type": "citation", "product_id": c, "catalog": "project-2020"} for c in cite or []]
    events += [{"type": "state", "state": f"REAL-TOKEN-{n}"}, {"type": "done", "cost_usd": 0.01, "trace_id": f"TRACE-{n}"}]
    return events


class FakeApi:
    """Answers each request with the next scripted stream and keeps what was sent."""

    def __init__(self, streams: list[list[dict]] | None = None, responses=None):
        self.streams = streams
        self.responses = responses
        self.sent: list[tuple[str, dict, float]] = []

    def __call__(self, request, timeout):
        self.sent.append((request.full_url, json.loads(request.data), timeout))
        i = len(self.sent) - 1
        if self.responses:
            response = self.responses[i]
            if isinstance(response, Exception):
                raise response
            return response
        return FakeResponse(sse(self.streams[i]))


def run(argv: list[str], api: FakeApi) -> int:
    return rd.main(argv, opener=api)


def test_bodies_are_built_as_the_ui_builds_them():
    report = {"report": {"records": []}, "signature": "REAL-SIGNATURE"}
    partners = turn_events(2, cite=["P1"])
    partners.insert(1, {"type": "partner_report", "report": report})
    api = FakeApi([turn_events(1, cite=["B1", "B2", "B1"]), partners, turn_events(3)])
    assert run(["--only", "cubby", "--api", "http://localhost:8010"], api) == 0

    (url1, body1, timeout), (url2, body2, _), (url3, body3, _) = api.sent
    assert timeout == 300
    assert url1 == "http://localhost:8010/api/chat"
    assert body1["messages"] == [{"role": "user", "content": "Is this cubby a good price?"}]
    assert "state" not in body1
    jpeg = Image.open(BytesIO(base64.b64decode(body1["photo"])))
    assert (jpeg.format, jpeg.size) == ("JPEG", (1024, 768))

    # Partners: its own endpoint, the answer as history (text deltas joined, citations once
    # each), the pressed message, the real token, and the typed question's photo again, once:
    # on its question, where the API searches with it and re-feeds it (F77).
    assert url2 == "http://localhost:8010/api/partners"
    assert body2 == {
        "messages": [
            {"role": "user", "content": "Is this cubby a good price?", "photo": body1["photo"]},
            {"role": "assistant", "content": "Answer 1, in two pieces.", "citations": ["B1", "B2"]},
            {"role": "user", "content": "", "kind": "partners"},
        ],
        "state": "REAL-TOKEN-1",
    }
    # Checkout: no photo of its own; the latest token; the earlier typed question keeps its photo
    # (F77: the API re-feeds it).
    assert url3 == "http://localhost:8010/api/chat"
    assert body3["messages"][0] == {
        "role": "user",
        "content": "Is this cubby a good price?",
        "photo": body1["photo"],
    }
    assert body3["messages"][-1] == {"role": "user", "content": "", "kind": "checkout"}
    assert body3["messages"][3] == {
        "role": "assistant",
        "content": "Answer 2, in two pieces.",
        "citations": ["P1"],
    }
    assert body3["state"] == "REAL-TOKEN-2"
    assert "photo" not in body3


def test_saved_events_carry_no_real_token_and_keep_their_timing():
    report = {"report": {"records": []}, "signature": "REAL-SIGNATURE"}
    partners = turn_events(2)
    partners.insert(1, {"type": "partner_report", "report": report})
    api = FakeApi([turn_events(1, cite=["B1"]), partners, turn_events(3)])
    assert run(["--only", "cubby"], api) == 0

    data = json.loads(rd.OUT.read_text())
    assert data["recorded_on"] == date.today().isoformat()
    (rec,) = data["recordings"]
    assert rec["id"] == "cubby"
    assert rec["title"] == "A photo, a price check, partners and checkout"
    assert [(r["kind"], r["text"], r.get("photo")) for r in rec["requests"]] == [
        ("text", "Is this cubby a good price?", "examples/cubby.jpg"),
        ("partners", "", None),
        ("checkout", "", None),
    ]
    text = rd.OUT.read_text()
    assert "REAL-TOKEN" not in text and "REAL-SIGNATURE" not in text and "TRACE-" not in text
    events = [e for r in rec["requests"] for e in r["events"]]
    assert [e["event"]["state"] for e in events if e["event"]["type"] == "state"] == ["replay"] * 3
    dones = [e["event"] for e in events if e["event"]["type"] == "done"]
    assert len(dones) == 3 and all(d == {"type": "done", "cost_usd": 0} for d in dones)
    for r in rec["requests"]:
        times = [e["t"] for e in r["events"]]
        assert all(isinstance(t, int) for t in times) and times == sorted(times)
    assert rec["requests"][1]["events"][1]["event"]["report"]["signature"] == "replay"


def test_a_flagged_figure_is_saved_and_sent_back_as_the_ui_has_it():
    # A figure the answer checks could not verify arrives in <unverified> tags (F51): the
    # recording keeps them, so a replay flags it too, and the next request sends the answer back
    # with them, as the UI does (the API strips them before the model reads the history).
    flagged = turn_events(1)
    flagged[2] = {"type": "text", "delta": "about <unverified>$34.00</unverified>."}
    api = FakeApi([flagged, turn_events(2), turn_events(3)])
    assert run(["--only", "cubby"], api) == 0
    (rec,) = json.loads(rd.OUT.read_text())["recordings"]
    assert rec["requests"][0]["events"][2]["event"] == flagged[2]
    sent = api.sent[1][1]["messages"][1]["content"]
    assert sent == "Answer 1, about <unverified>$34.00</unverified>."


def test_a_turns_record_goes_back_on_its_answer_and_is_never_saved():
    with_record = turn_events(1)
    for event in with_record:
        if event["type"] == "state":
            event["record"] = "REAL-RECORD-1"
    api = FakeApi([with_record, turn_events(2), turn_events(3)])
    assert run(["--only", "cubby"], api) == 0
    assert api.sent[1][1]["messages"][1]["record"] == "REAL-RECORD-1"
    assert api.sent[2][1]["messages"][1]["record"] == "REAL-RECORD-1"
    assert "record" not in api.sent[2][1]["messages"][3]
    text = rd.OUT.read_text()
    assert "REAL-RECORD" not in text and '"record"' not in text


def test_citations_are_the_first_20_cited_ids():
    ids = [f"B{i:02d}" for i in range(25)]
    api = FakeApi([turn_events(1, cite=ids), turn_events(2), turn_events(3), turn_events(4)])
    assert run(["--only", "train"], api) == 0
    assert api.sent[1][1]["messages"][1]["citations"] == ids[:20]
    # A turn that cited nothing sends no citations key.
    assert "citations" not in api.sent[2][1]["messages"][3]


def test_history_is_trimmed_as_the_ui_trims_it():
    messages = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}] * 12
    messages.append({"role": "user", "content": "last"})
    trimmed = rd.trim_history(messages)
    assert len(trimmed) == 21 and trimmed[0]["role"] == "user" and trimmed[-1]["content"] == "last"
    long = [
        {"role": "user", "content": "x" * 45_000},
        {"role": "assistant", "content": "y" * 14_000},
    ]
    long.append({"role": "user", "content": "z" * 2_000, "citations": []})
    assert rd.trim_history(long) == long[2:]


@pytest.mark.parametrize(
    "stream",
    [
        turn_events(1, error=True),
        [e for e in turn_events(1) if e["type"] != "done"],
    ],
    ids=["error", "no-done"],
)
def test_a_request_that_fails_stops_and_leaves_the_file_alone(stream, capsys):
    api = FakeApi([turn_events(1), stream])
    assert run(["--only", "train"], api) == 1
    assert len(api.sent) == 2
    assert rd.OUT.read_text() == EMPTY
    assert "train" in capsys.readouterr().err


@pytest.mark.parametrize(
    "response",
    [
        urllib.error.HTTPError("http://x/api/chat", 429, "Too Many Requests", {}, None),
        urllib.error.URLError("connection refused"),
        FakeResponse(b"<html>proxy error</html>", content_type="text/html"),
    ],
    ids=["http-error", "unreachable", "not-sse"],
)
def test_an_api_that_does_not_stream_fails(response):
    assert run(["--only", "table"], FakeApi(responses=[response])) == 1
    assert rd.OUT.read_text() == EMPTY


def test_only_replaces_one_recording_and_keeps_the_others():
    old = {
        "recorded_on": "2026-12-01",
        "recordings": [
            {"id": "table", "title": "old table", "requests": []},
            {"id": "cubby", "title": "old cubby", "requests": []},
        ],
    }
    rd.OUT.write_text(json.dumps(old))
    assert run(["--only", "table"], FakeApi([turn_events(1)])) == 0
    data = json.loads(rd.OUT.read_text())
    assert [r["id"] for r in data["recordings"]] == ["cubby", "table"]  # DEMOS order
    assert data["recordings"][0]["title"] == "old cubby"
    assert data["recordings"][1]["title"] == "Which kids’ table wipes clean?"


def test_an_unknown_demo_is_refused():
    with pytest.raises(SystemExit) as exit_:
        run(["--only", "nope"], FakeApi([]))
    assert exit_.value.code == 2


def test_dry_run_prints_every_request_and_sends_nothing(capsys):
    api = FakeApi([])
    assert run(["--dry-run"], api) == 0
    assert api.sent == []
    assert rd.OUT.read_text() == EMPTY
    out = capsys.readouterr().out
    for demo_id, _, requests in rd.DEMOS:
        assert f"[{demo_id}]" in out
        for request in requests:
            assert request.get("text", f'"kind": "{request["kind"]}"') in out
    assert "POST http://localhost:8000/api/partners" in out
    assert "1024x768 JPEG" in out


def test_photos_are_downsized_flattened_on_white_and_encoded_at_quality_90(tmp_path):
    path = tmp_path / "clear.png"
    image = Image.new("RGBA", (2000, 1000), (0, 0, 0, 0))
    image.paste((20, 120, 60, 255), (0, 0, 1000, 1000))
    image.save(path)
    photo = rd.prepare_photo(path)
    jpeg = Image.open(BytesIO(base64.b64decode(photo)))
    assert (jpeg.format, jpeg.size, jpeg.mode) == ("JPEG", (1024, 512), "RGB")
    assert all(channel > 245 for channel in jpeg.getpixel((900, 256)))  # transparency on white
    assert rd.fit_within(3000, 2000) == (1024, 683)
    assert rd.fit_within(800, 600) == (800, 600)
