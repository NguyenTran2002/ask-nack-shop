"""Generate the start page's example photos with OpenAI's image model, within a spending cap.

usage:
  uv run python web/scripts/example_photos.py --price-per-image USD --spend-file PATH \
      [--cap 50] [--budget 3] [--model ID] [--size 1536x1024] [--quality medium] \
      [--only ID] [--dry-run]

The prompts live in example_photos.json beside this script; each photo is saved to
web/public/examples/<file> as a JPEG (1,024 px long edge, quality 85, no metadata).

Money:
- --price-per-image must be an upper bound on one call's real cost: it is what the spend file
  records and what the cap is checked against. If a response's token usage prices higher, the
  script warns; raise the price before the next run.
- Before each call the script sums `usd` over every line of the spend file (shared with other
  media work) and over this script's own lines, and refuses a call that would pass --cap or
  --budget. A spend line whose `usd` isn't a finite number of at least 0 stops it.
- The spend file is append-only: nothing is ever rewritten or deleted, and every line is fsynced
  before the script moves on. Each call first appends a `reserved` line at the price, so a call
  cut off mid-way (Ctrl-C, a crash) still counts. After the call, a second line with the same
  `call` id supersedes it: `done` (with the usage and the output), `uncertain` (a timeout, a lost
  connection, a 408, 409 or 5xx: it may have been billed, so it keeps the price) or `void` (a
  clean 4xx refusal, which isn't billed: usd 0). Summing counts each call once: its done or
  uncertain line, else nothing if it was voided, else its reservation. The client never retries.
- Any reader of the spend file (the ad's spending included) must count with `spent()`, or the
  same rule: one figure per `call` id. A plain sum of `usd` over every line counts a finished
  call twice (its reservation and its done line).
- It assumes one process at a time: the check before a call and its reservation are not atomic
  across processes.

The key comes from OPENAI_API_KEY in the environment only, and is never printed. --dry-run
prints the plan and its estimated cost, and calls nothing.
"""

import argparse
import base64
import json
import math
import os
import re
import sys
import uuid
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

from openai import APIStatusError, OpenAI, OpenAIError
from PIL import Image, ImageOps

WHO = "web/example-photos"
HERE = Path(__file__).resolve().parent
PROMPTS = HERE / "example_photos.json"
OUT_DIR = HERE.parent / "public" / "examples"
REPO = HERE.parent.parent
LONG_EDGE = 1024
JPEG_QUALITY = 85
# Standard prices per 1M tokens, the same for gpt-image-2, 2.5 and 2.6
# (developers.openai.com/api/docs/pricing, checked 2026-12-08). No text-output price is listed
# for image models, so text output is priced as image output: an upper bound, for the warning only.
PER_MILLION = {"text_in": 5.00, "image_in": 8.00, "text_out": 30.00, "image_out": 30.00}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--price-per-image", type=float, required=True, metavar="USD", help="an upper bound"
    )
    parser.add_argument("--spend-file", type=Path, required=True, metavar="PATH")
    parser.add_argument("--cap", type=float, default=50.0, help="all media spending, USD")
    parser.add_argument("--budget", type=float, default=3.0, help="this script's share, USD")
    parser.add_argument("--model", default="gpt-image-2.6-sunburst")
    parser.add_argument("--size", default="1536x1024")
    parser.add_argument("--quality", default="medium")
    parser.add_argument("--only", metavar="ID", help="generate one photo only")
    parser.add_argument("--dry-run", action="store_true", help="print the plan; call nothing")
    args = parser.parse_args(argv)
    for flag in ("price_per_image", "cap", "budget"):
        value = getattr(args, flag)
        if not (math.isfinite(value) and value > 0):
            parser.error(f"--{flag.replace('_', '-')} must be a finite number above zero")
    return args


def load_entries(only: str | None) -> list[dict]:
    entries = json.loads(PROMPTS.read_text(encoding="utf-8"))
    if only is None:
        return entries
    chosen = [entry for entry in entries if entry["id"] == only]
    if not chosen:
        known = ", ".join(entry["id"] for entry in entries)
        sys.exit(f"no photo with id {only!r} (known: {known})")
    return chosen


def spent(spend_file: Path) -> tuple[float, float]:
    """Return (everything in the spend file, this script's own lines), in USD.

    Lines that share a `call` id are one call. A later line that isn't `reserved` or `void`
    supersedes the reservation (the highest such usd counts); a `void` line cancels a call that
    has nothing but its reservation, never one with a done or uncertain line.
    """
    if not spend_file.exists():
        return 0.0, 0.0
    total = mine = 0.0
    calls: dict[str, dict] = {}
    for number, line in enumerate(spend_file.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            usd = record["usd"]
        except (ValueError, KeyError, TypeError):
            usd = None
        valid = isinstance(usd, int | float) and not isinstance(usd, bool)
        if not (valid and math.isfinite(usd) and usd >= 0) or (
            "call" in record and not (isinstance(record["call"], str) and record["call"])
        ):
            sys.exit(
                f"{spend_file}:{number}: not a JSON line with a finite usd of at least 0 "
                "(and a non-empty call id, if any); fix it first"
            )
        if "call" not in record:
            total += usd
            mine += usd if record.get("who") == WHO else 0.0
            continue
        call = calls.setdefault(
            record["call"], {"reserved": 0.0, "final": None, "void": False, "mine": False}
        )
        status = record.get("status")
        if status == "reserved":
            call["reserved"] = max(call["reserved"], usd)
        elif status == "void":
            call["void"] = True
        else:
            call["final"] = usd if call["final"] is None else max(call["final"], usd)
        call["mine"] = call["mine"] or record.get("who") == WHO
    for call in calls.values():
        if call["final"] is not None:
            usd = call["final"]
        else:
            usd = 0.0 if call["void"] else call["reserved"]
        total += usd
        mine += usd if call["mine"] else 0.0
    return total, mine


def refusal(total: float, mine: float, price: float, args: argparse.Namespace) -> str | None:
    # Negated, so a NaN anywhere refuses. Rounded, so float sums (0.1 + 0.2 ...) never refuse a
    # call that lands exactly on a limit.
    if not (round(total + price, 6) <= args.cap):
        return f"the cap: ${total:.4f} spent + ${price:.4f} would pass ${args.cap:.2f}"
    if not (round(mine + price, 6) <= args.budget):
        return f"this task's budget: ${mine:.4f} spent + ${price:.4f} would pass ${args.budget:.2f}"
    return None


def token_cost(usage: dict | None) -> float | None:
    """What a response's usage costs at PER_MILLION, or None without usage."""
    if not usage:
        return None
    inputs = usage.get("input_tokens_details") or {}
    outputs = usage.get("output_tokens_details") or {}
    if inputs:
        tokens_in = inputs.get("text_tokens", 0) * PER_MILLION["text_in"]
        tokens_in += inputs.get("image_tokens", 0) * PER_MILLION["image_in"]
    else:
        tokens_in = usage.get("input_tokens", 0) * PER_MILLION["image_in"]
    if outputs:
        tokens_out = outputs.get("text_tokens", 0) * PER_MILLION["text_out"]
        tokens_out += outputs.get("image_tokens", 0) * PER_MILLION["image_out"]
    else:
        tokens_out = usage.get("output_tokens", 0) * PER_MILLION["image_out"]
    return (tokens_in + tokens_out) / 1_000_000


def dry_run(entries: list[dict], args: argparse.Namespace) -> None:
    spend_file = args.spend_file.resolve()
    total, mine = spent(spend_file)
    price = args.price_per_image
    state = "existing" if spend_file.exists() else "new, not created by a dry run"
    print(f"spend file: {spend_file} ({state})")
    print(f"plan: {len(entries)} call(s) to {args.model}, {args.size}, quality {args.quality}")
    for entry in entries:
        print(f"  {entry['id']:<10} -> {display(OUT_DIR / entry['file'])}  ${price:.4f}")
    estimate = price * len(entries)
    print(f"estimated total: ${estimate:.4f}")
    print(
        f"spent so far: ${total:.4f} of the ${args.cap:.2f} cap, "
        f"${mine:.4f} of this task's ${args.budget:.2f} budget"
    )
    for index in range(len(entries)):
        reason = refusal(total + price * index, mine + price * index, price, args)
        if reason:
            print(f"would refuse call {index + 1} ({entries[index]['id']}): {reason}")
            return
    print("fits within the cap and the budget")


def save_photo(b64: str, path: Path) -> None:
    image = Image.open(BytesIO(base64.b64decode(b64)))
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((LONG_EDGE, LONG_EDGE), Image.Resampling.LANCZOS)
    image.info = {}  # no ICC profile, EXIF or comments carried into the JPEG
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, "JPEG", quality=JPEG_QUALITY, optimize=True)


def display(path: Path) -> str:
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def scrub(text: str) -> str:
    """Hide the key itself, and anything shaped like one (OpenAI's 401 echoes part of a key)."""
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        text = text.replace(key, "[key]")
    return re.sub(r"sk-[^\s'\"]+", "sk-…", text)


def make_client() -> OpenAI:
    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is not set: load it into this command's environment first")
    return OpenAI(max_retries=0)  # a retry could bill a second image behind one reservation


def open_spend_file(args: argparse.Namespace) -> Path:
    """Before any call: make sure the spend file can be appended to, and say what it holds."""
    spend_file = args.spend_file.resolve()
    existed = spend_file.exists()
    try:
        spend_file.parent.mkdir(parents=True, exist_ok=True)
        with spend_file.open("a", encoding="utf-8"):
            pass
    except OSError as error:
        sys.exit(f"cannot append to the spend file {spend_file}: {error}")
    total, mine = spent(spend_file)
    print(f"spend file: {spend_file} ({'existing' if existed else 'new'})")
    print(
        f"spent so far: ${total:.4f} of the ${args.cap:.2f} cap, "
        f"${mine:.4f} of this task's ${args.budget:.2f} budget",
        flush=True,
    )
    return spend_file


def append_line(spend_file: Path, line: dict) -> None:
    """Append one JSON line and fsync it; if the file doesn't end with a newline, add one first."""
    data = (json.dumps(line) + "\n").encode("utf-8")
    with spend_file.open("a+b") as handle:  # every write lands at the end, whatever was read
        if handle.seek(0, os.SEEK_END):
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                data = b"\n" + data
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def is_clean_refusal(error: OpenAIError) -> bool:
    """A 4xx the server refused before doing the work, so nothing was billed.

    408 (request timeout) and 409 (conflict) may come after work was done: they count as uncertain.
    """
    return (
        isinstance(error, APIStatusError)
        and 400 <= error.status_code < 500
        and error.status_code not in (408, 409)
    )


def settle(spend_file: Path, reservation: dict, outcome: dict) -> None:
    """Append the line that supersedes a reservation: the same `call` id, a new status."""
    now = {"time": datetime.now(UTC).isoformat(timespec="seconds")}
    append_line(spend_file, reservation | now | outcome)


def generate(entries: list[dict], args: argparse.Namespace, client=None) -> None:
    if client is None:
        client = make_client()
    spend_file = open_spend_file(args)
    price = args.price_per_image
    for entry in entries:
        total, mine = spent(spend_file)
        reason = refusal(total, mine, price, args)
        if reason:
            sys.exit(f"refusing {entry['id']}: {reason}")
        out = OUT_DIR / entry["file"]
        reservation = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "who": WHO,
            "model": args.model,
            "size": args.size,
            "quality": args.quality,
            "id": entry["id"],
            "usd": price,
            "usage": None,
            "output": None,
            "call": uuid.uuid4().hex,
            "status": "reserved",
        }
        append_line(spend_file, reservation)  # counted from here, even if the call is cut off
        print(f"{entry['id']}: calling {args.model} ({args.size}, {args.quality})", flush=True)
        try:
            response = client.images.generate(
                model=args.model,
                prompt=entry["prompt"],
                size=args.size,
                quality=args.quality,
                n=1,
            )
        except OpenAIError as error:
            status = getattr(error, "status_code", None)
            message = f"{entry['id']}: {type(error).__name__} {status or ''}: {scrub(str(error))}"
            kind = f"{type(error).__name__} {status or ''}".strip()
            if is_clean_refusal(error):
                settle(spend_file, reservation, {"status": "void", "usd": 0, "error": kind})
                sys.exit(f"{message} (refused, not billed: reservation voided)")
            settle(spend_file, reservation, {"status": "uncertain", "error": kind})
            sys.exit(f"{message} (may have been billed: kept at ${price:.4f})")
        # Anything else (Ctrl-C included) leaves the reservation in place, at the price.
        usage = response.usage.model_dump() if response.usage is not None else None
        saved = None
        try:
            save_photo(response.data[0].b64_json, out)
            saved = display(out)
        finally:
            settle(spend_file, reservation, {"status": "done", "usage": usage, "output": saved})
        print(f"{entry['id']}: saved {saved}; usage {json.dumps(usage)}", flush=True)
        cost = token_cost(usage)
        if cost is not None and cost > price:
            print(
                f"warning: {entry['id']}: its usage prices at ${cost:.4f}, above "
                f"--price-per-image ${price:.4f}; raise the price before the next call",
                file=sys.stderr,
            )
    total, mine = spent(spend_file)
    print(f"spend file total ${total:.4f}; this task ${mine:.4f}")


def main() -> None:
    args = parse_args()
    entries = load_entries(args.only)
    if args.dry_run:
        dry_run(entries, args)
    else:
        generate(entries, args)


if __name__ == "__main__":
    main()
