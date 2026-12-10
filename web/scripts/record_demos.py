"""Record real NACK Shop conversations from the API for Flow's replays (the Demo menu).

Each demo in DEMOS is one conversation. Its requests are sent in order to POST /api/chat (typed
messages and Checkout) or POST /api/partners (Partners), each body built exactly as the web UI
builds it (web/src/state/history.ts and useSession.ts): the finished turns as history (the answer
is the turn's text deltas joined, flagged figures still in their `<unverified>` tags, which the API
strips; its citations the first 20 cited IDs, a pressed button's message
`{"role": "user", "content": "", "kind": ...}`; an earlier typed question takes its photo along and
an answer its turn's signed record, F77), trimmed to 21 messages and 60,000 characters, the latest
signed state token, and the photo: a typed request's own (read from web/public/, downsized to a
1,024 px JPEG at quality 90, base64), or for Partners the latest typed request's again, once (on
that question while the history holds it, else on top). Every server-sent event is saved with its
arrival time in ms from the request, so a replay keeps the real pacing. Saved `state` events carry
"replay" instead of the token and no record (the real ones go only into the next requests), and
partner reports carry "replay" instead of their signature: a recording holds nothing the server
signed.

Paid: every request is a real agent run. Needs the API running: `make api` (on :8000), or
`make api API_PORT=8010` with `--api http://localhost:8010`.

    uv run python web/scripts/record_demos.py [--api http://localhost:8000] [--only ID] [--dry-run]

Writes web/src/demo/recordings.json (`--only` replaces that one recording and keeps the others). A
request that ends in an error, or without `done`, stops the run with exit code 1 and leaves the
file as it was. `--dry-run` prints the requests it would send, and sends nothing.
"""

import argparse
import base64
import http.client
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

WEB = Path(__file__).resolve().parent.parent
OUT = WEB / "src" / "demo" / "recordings.json"
PUBLIC = WEB / "public"

# (id, title shown in the Demo menu, the requests in order as one conversation)
DEMOS: list[tuple[str, str, list[dict]]] = [
    (
        "cubby",
        "A photo, a price check, partners and checkout",
        [
            {"kind": "text", "text": "Is this cubby a good price?", "photo": "examples/cubby.jpg"},
            {"kind": "partners"},
            {"kind": "checkout"},
        ],
    ),
    (
        "train",
        "A train set, a follow-up and a cart change",
        [
            {"kind": "text", "text": "A wooden train set under $40"},
            {"kind": "text", "text": "Which of those suits a three-year-old best?"},
            {"kind": "checkout"},
            {"kind": "text", "text": "Make it two of those"},
        ],
    ),
    (
        "table",
        "Which kids’ table wipes clean?",
        [{"kind": "text", "text": "Which kids’ table wipes clean?"}],
    ),
]

# The UI's limits (web/src/state/history.ts, web/src/photo.ts).
MAX_HISTORY = 21
MAX_HISTORY_CHARS = 60_000
MAX_CITATIONS = 20
PHOTO_MAX_SIDE = 1024
JPEG_QUALITY = 90
TIMEOUT = 300
PLACEHOLDER = "replay"

Opener = Callable[..., object]


class DemoFailed(Exception):
    """A request that didn't finish: the run stops and the file is left alone."""


@dataclass
class Turn:
    """A finished request, as the UI keeps it for the next request's history."""

    kind: str
    text: str
    photo: str | None
    answer: str
    citations: list[str]
    record: str | None = None  # the signed record its `state` event brought (F77)


def fit_within(width: int, height: int, limit: int = PHOTO_MAX_SIDE) -> tuple[int, int]:
    """The UI's fitWithin: inside `limit` on the long edge, aspect kept, never upscaled."""
    scale = min(1, limit / max(width, height))
    # Math.round: halves round up.
    return max(1, int(width * scale + 0.5)), max(1, int(height * scale + 0.5))


def prepare_photo(path: Path) -> str:
    """The UI's preparePhoto: EXIF orientation, downsized, flattened on white, JPEG q90, base64."""
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        image = image.convert("RGBA")
        size = fit_within(*image.size)
        if size != image.size:
            image = image.resize(size, Image.Resampling.LANCZOS)
        flat = Image.new("RGB", image.size, (255, 255, 255))
        flat.paste(image, mask=image.getchannel("A"))
    buffer = BytesIO()
    flat.save(buffer, "JPEG", quality=JPEG_QUALITY)
    return base64.b64encode(buffer.getvalue()).decode()


def user_message(turn: Turn) -> dict:
    if turn.kind == "text":
        return {"role": "user", "content": turn.text}
    return {"role": "user", "content": "", "kind": turn.kind}


def to_messages(turns: list[Turn]) -> list[dict]:
    """The UI's toMessages: an earlier typed question takes its photo along, an answer its
    turn's record."""
    messages: list[dict] = []
    for turn in turns:
        user = user_message(turn)
        if turn.kind == "text" and turn.photo:
            user["photo"] = turn.photo
        assistant: dict = {"role": "assistant", "content": turn.answer}
        if turn.citations:
            assistant["citations"] = turn.citations[:MAX_CITATIONS]
        if turn.record:
            assistant["record"] = turn.record
        messages += [user, assistant]
    return messages


def _chars(message: dict) -> int:
    return len(message["content"]) + sum(len(c) for c in message.get("citations", []))


def trim_history(messages: list[dict]) -> list[dict]:
    """The UI's trimHistory: drop the oldest pairs until both limits hold; keep the last."""
    last = len(messages) - 1
    start = 0
    chars = sum(_chars(m) for m in messages)
    while start < last and (len(messages) - start > MAX_HISTORY or chars > MAX_HISTORY_CHARS):
        chars -= _chars(messages[start])
        start += 1
        while start < last and messages[start]["role"] != "user":
            chars -= _chars(messages[start])
            start += 1
    return messages[start:]


def build_request(turns: list[Turn], turn: Turn, state: str | None) -> tuple[str, dict]:
    """The endpoint and body for `turn`, after the finished `turns`. A Partners press sends the
    typed question's photo once: on the question while the history holds it, else on top."""
    body: dict = {"messages": trim_history([*to_messages(turns), user_message(turn)])}
    if state:
        body["state"] = state
    on_question = turn.kind == "partners" and any(
        turn.photo and m.get("photo") == turn.photo for m in body["messages"]
    )
    if turn.photo and not on_question:
        body["photo"] = turn.photo
    return ("partners" if turn.kind == "partners" else "chat"), body


def last_typed_photo(turns: list[Turn]) -> str | None:
    """The photo of the latest typed request (a Partners press sends it along)."""
    typed = [t for t in turns if t.kind == "text"]
    return typed[-1].photo if typed else None


def stream(api: str, endpoint: str, body: dict, opener: Opener) -> list[dict]:
    """POST the body and return every server-sent event with its arrival time in ms."""
    request = urllib.request.Request(
        f"{api}/api/{endpoint}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    events: list[dict] = []
    start = time.monotonic()
    try:
        with opener(request, timeout=TIMEOUT) as response:
            kind = response.headers.get("content-type") or ""
            if not kind.startswith("text/event-stream"):
                raise DemoFailed(
                    f"the API answered {kind or 'without a content type'}, not a stream"
                )
            data: list[str] = []
            for raw in response:
                line = raw.decode("utf-8").rstrip("\r\n")
                if line.startswith("data:"):
                    data.append(line[5:].removeprefix(" "))
                elif line == "" and data:
                    try:
                        event = json.loads("\n".join(data))
                    except json.JSONDecodeError:
                        event = None  # a broken frame is skipped, as the UI skips it
                    data = []
                    if event is not None:
                        t = round((time.monotonic() - start) * 1000)
                        events.append({"t": t, "event": event})
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as e:
        raise DemoFailed(f"POST /api/{endpoint} failed: {e}") from e
    return events


def answer_of(events: list[dict]) -> str:
    return "".join(e["event"]["delta"] for e in events if e["event"]["type"] == "text")


def citations_of(events: list[dict]) -> list[str]:
    """Each cited product once, in the order cited (the UI's turn.citations)."""
    cited: list[str] = []
    for e in events:
        if e["event"]["type"] == "citation" and e["event"]["product_id"] not in cited:
            cited.append(e["event"]["product_id"])
    return cited


def state_of(events: list[dict]) -> str | None:
    states = [e["event"]["state"] for e in events if e["event"]["type"] == "state"]
    return states[-1] if states else None


def record_of(events: list[dict]) -> str | None:
    """The turn's signed record, from its `state` event (F77)."""
    records = [e["event"].get("record") for e in events if e["event"]["type"] == "state"]
    return records[-1] if records else None


def scrub(events: list[dict]) -> list[dict]:
    """The events as saved: no state token, no report signature, no cost, no trace id (the UI reads neither)."""
    saved = []
    for e in events:
        event = e["event"]
        if event["type"] == "state":
            event = {**{k: v for k, v in event.items() if k != "record"}, "state": PLACEHOLDER}
        elif event["type"] == "partner_report":
            event = {**event, "report": {**event["report"], "signature": PLACEHOLDER}}
        elif event["type"] == "done":
            event = {**{k: v for k, v in event.items() if k != "trace_id"}, "cost_usd": 0}
        saved.append({"t": e["t"], "event": event})
    return saved


def next_turn(request: dict, earlier: list[Turn]) -> Turn:
    """The turn for the next request: its own photo read and prepared, or Partners' photo again."""
    kind = request["kind"]
    if kind == "text":
        photo = prepare_photo(PUBLIC / request["photo"]) if request.get("photo") else None
        return Turn(kind, request["text"], photo, "", [])
    photo = last_typed_photo(earlier) if kind == "partners" else None
    return Turn(kind, "", photo, "", [])


def record_demo(demo: tuple[str, str, list[dict]], api: str, opener: Opener) -> tuple[dict, float]:
    """Run one demo against the API; its recording and what it cost."""
    demo_id, title, requests = demo
    turns: list[Turn] = []
    state: str | None = None
    saved: list[dict] = []
    cost = 0.0
    for request in requests:
        turn = next_turn(request, turns)
        endpoint, body = build_request(turns, turn, state)
        label = request.get("text") or f"[{request['kind']}]"
        events = stream(api, endpoint, body, opener)
        error = next((e["event"] for e in events if e["event"]["type"] == "error"), None)
        if error:
            raise DemoFailed(
                f"{label!r} ended in an error: {error.get('code')} {error.get('message')}"
            )
        done = next((e["event"] for e in events if e["event"]["type"] == "done"), None)
        if done is None:
            raise DemoFailed(f"{label!r} ended without done")
        turn.answer, turn.citations = answer_of(events), citations_of(events)
        turn.record = record_of(events)
        state = state_of(events) or state
        turns.append(turn)
        cost += done.get("cost_usd") or 0.0
        print(
            f"[{demo_id}] {label}\n  {len(events)} events, ${done.get('cost_usd') or 0:.4f}\n"
            f"  {turn.answer[:160]!r}\n"
        )
        entry: dict = {"kind": turn.kind, "text": turn.text}
        if request.get("photo"):
            entry["photo"] = request["photo"]
        saved.append({**entry, "events": scrub(events)})
    return {"id": demo_id, "title": title, "requests": saved}, cost


def _photo_size(photo: str) -> str:
    with Image.open(BytesIO(base64.b64decode(photo))) as jpeg:
        width, height = jpeg.size
    return f"<{width}x{height} JPEG, {len(photo):,} base64 characters>"


def shown(body: dict) -> dict:
    """A body for printing: each photo as its size, not its bytes."""
    messages = [
        {**m, "photo": _photo_size(m["photo"])} if "photo" in m else m for m in body["messages"]
    ]
    shown_body = {**body, "messages": messages}
    if "photo" in body:
        shown_body["photo"] = _photo_size(body["photo"])
    return shown_body


def dry_run(demos: list[tuple[str, str, list[dict]]], api: str) -> None:
    """Print each request as it would be sent; answers, citations and tokens are placeholders."""
    for demo_id, title, requests in demos:
        print(f"[{demo_id}] {title}")
        turns: list[Turn] = []
        state = None
        for i, request in enumerate(requests, 1):
            turn = next_turn(request, turns)
            endpoint, body = build_request(turns, turn, state)
            print(f"  {i}. POST {api}/api/{endpoint}")
            print("     " + json.dumps(shown(body), ensure_ascii=False))
            turn.answer = f"<NACK's answer to request {i}>"
            state = f"<the state token from request {i}>"
            turns.append(turn)
        print()


def main(argv: list[str] | None = None, opener: Opener = urllib.request.urlopen) -> int:
    parser = argparse.ArgumentParser(description="Record Flow's replays from the API (paid).")
    parser.add_argument("--api", default="http://localhost:8000", help="the API's base URL")
    parser.add_argument("--only", help="record just this demo, keeping the others")
    parser.add_argument("--dry-run", action="store_true", help="print the requests; send nothing")
    args = parser.parse_args(argv)
    ids = [d[0] for d in DEMOS]
    if args.only and args.only not in ids:
        parser.error(f"--only: no demo {args.only!r} (demos: {', '.join(ids)})")
    demos = [d for d in DEMOS if not args.only or d[0] == args.only]
    api = args.api.rstrip("/")
    if args.dry_run:
        dry_run(demos, api)
        return 0

    existing = json.loads(OUT.read_text()) if OUT.exists() else {"recordings": []}
    kept = {r["id"]: r for r in existing.get("recordings", [])} if args.only else {}
    total = 0.0
    for demo in demos:
        try:
            recording, cost = record_demo(demo, api, opener)
        except DemoFailed as e:
            print(f"[{demo[0]}] stopped: {e}. {OUT.name} is unchanged.", file=sys.stderr)
            return 1
        kept[recording["id"]] = recording
        total += cost
    recordings = sorted(
        kept.values(), key=lambda r: ids.index(r["id"]) if r["id"] in ids else len(ids)
    )
    data = {"recorded_on": date.today().isoformat(), "recordings": recordings}
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"Wrote {OUT} (this run: ${total:.4f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
