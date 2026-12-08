"""The color pass (ARCHITECTURE.md 4.5): a vision model labels each product's main photo with a
primary and an optional secondary color from the fixed list in `nackshop.contracts.colors`.

One request per product, the photo only, thinking off, a strict JSON schema with `null` for "can't
tell", two workers (Roar's server has two slots). Every row is a `ColorRecord` stamped with the
model and the prompt version, so a later run with another model or prompt stays comparable.

The run is resumable: rows are appended as they arrive, IDs already in the output are skipped, and
the file is sorted by product ID at the end.

    uv run python -m nackshop.enrichment.colors --catalog project-2020 [--limit N] [--prompt V]
"""

from __future__ import annotations

import base64
import csv
import json
import logging
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args

import openai
import typer
from pydantic import BaseModel, ConfigDict, ValidationError

from nackshop.config import get_settings
from nackshop.contracts.colors import COLORS, Color, ColorRecord
from nackshop.contracts.products import Catalog

if TYPE_CHECKING:
    from collections.abc import Collection

    from nackshop.contracts.llm import ChatClient

log = logging.getLogger(__name__)

# The current prompt. Add a new entry to PROMPTS (never edit an old one) when the instructions or
# the examples change. The stamped value adds the variant, e.g. "colors-v2-zero-shot".
PROMPT_VERSION = "colors-v2"
DEFAULT_MODEL = "gemma-4-26b"
# Zero-shot by default: on the first check (2026-12-07, 40 products, not the examples) few-shot did
# not beat it (primary 25/40 vs 27/40, both colors 19/40 each), so the examples stay out
# (ARCHITECTURE 7.6). They are kept below for the record and for a later re-check.
DEFAULT_FEW_SHOT = False
MAX_TOKENS = 200  # thinking off: the answer is about 25 tokens
# Thinking is off by default (F18). `thinking=True` is opt-in, measured but not adopted: Roar's
# tested budget, a hard stop well above it, and "-thinking" in the stamped version.
THINKING_BUDGET_TOKENS = 4096
THINKING_MAX_TOKENS = 6000
REQUEST_TIMEOUT_S = 300.0
CONNECT_TIMEOUT_S = 15.0  # a dead link shows in seconds, not after the 300 s read timeout
# A timeout or dropped connection: wait, then ask for the same product again (enough to ride out a
# Wi-Fi drop or the server restarting); after the last wait, stop the run cleanly.
CONNECTION_RETRY_DELAYS_S: tuple[float, ...] = (5.0, 15.0, 45.0, 120.0)
SERVER_ERROR_RETRY_DELAY_S = 5.0  # an HTTP 5xx gets one retry, then the product fails
MAX_WORKERS = 2  # Roar's server has two request slots; more only queue
MAX_CONSECUTIVE_FAILURES = 20  # stop a run that fails product after product

MANIFESTS: dict[str, Path] = {
    "project-2020": Path("manifests/project-2020.csv"),
    "extended-2023": Path("manifests/extended-2023.csv"),
}
IMAGE_SUBDIRS: dict[str, str] = {"project-2020": "project", "extended-2023": "extended"}

SYSTEM_PROMPT_V1 = f"""You label the colors of one product from its main photo in an online \
store's catalog.

Answer with JSON only: "color_primary" and "color_secondary", each one of {", ".join(COLORS)}, \
or null.

How to judge:
- Judge the product itself. Ignore the background, scenery, props, the person wearing or holding \
it, and text or logos added to the photo.
- color_primary: the color that covers the largest visible part of the product.
- color_secondary: a second color that also covers a large part of the product (about a quarter \
or more), as on a two-tone item. Otherwise null. Small details (trim, buttons, wheels, labels, \
printed text) don't count. Never repeat the primary color.
- multicolor: three or more prominent colors with none clearly dominant, as in rainbow designs, \
colorful all-over prints, or a set of items in different colors. Then color_secondary is null. \
Never use multicolor as color_secondary.
- A pattern in shades of one color (camouflage greens, light and dark blue stripes) takes that \
color.
- clear: transparent, see-through material without a tint (clear plastic, glass). Tinted \
see-through material takes its tint.
- silver and gold: shiny metallic finishes only (chrome, steel, aluminum, foil, brass). Matte gray \
is gray; flat yellow is yellow.
- Nearest name: navy, teal and turquoise are blue; maroon and burgundy are red; magenta and \
fuchsia are pink; violet and lavender are purple; olive is green; cream, tan, khaki and light \
natural wood are beige; darker wood is brown; ivory and off-white are white; charcoal is gray.
- Packaging: judge the product, not its box. If the product shows through a window or stands \
beside its box, judge the product. If only a closed box or package is visible (a board game or \
puzzle box, a boxed toy you can't see), both are null.
- Use null for both whenever you can't tell (the product isn't visible, or the photo is too \
unclear to judge). Never guess."""

# v2 states the shared labeling guide's rules (data/enrichment/check/labeling-guide.md), written
# from v1's misses: multicolor by coverage, two-tone is never multicolor, steel is silver, judge the
# item inside a blister or window pack.
SYSTEM_PROMPT_V2 = f"""You label the colors of one product from its main photo in an online \
store's catalog.

Answer with JSON only: "color_primary" and "color_secondary", each one of {", ".join(COLORS)}, \
or null.

Rules:
1. Judge the product itself. Ignore the background, scenery, props, the person wearing or holding \
it, and any text overlays. A white backdrop is not the product's color.
2. color_primary: the color that covers the largest visible share of the product.
3. color_secondary: a second color that covers a substantial part of the product, roughly a fifth \
or more. Small accents, logos, trim, labels and printed text don't count. If there is no such \
color, it is null. It never repeats the primary.
4. multicolor: only when no single color covers about half of the product AND three or more \
colors are each prominent (rainbow toys, patterned prints, assortments of items in different \
colors). Two-tone products are not multicolor: give the primary and the secondary. When the \
primary is multicolor, the secondary is null; multicolor is never the secondary.
5. Metals: steel, chrome and aluminum finishes are silver, even when they look grayish; brass and \
gold-tone finishes are gold. Gray is for matte gray materials and plastics.
6. clear: transparent or see-through as the dominant look (glass, clear plastic).
7. Packaging: if the product itself can be seen (in a blister pack, through a window box, or next \
to its box), label the product, not the packaging. If only a closed, opaque box shows and the \
product can't be seen (a board game or puzzle box, a picture of the product printed on a box), \
both are null.
8. Can't tell (the photo shows several different products and it's unclear which one is for \
sale, or the product is too small or unclear): both null. Never guess.
9. Nearest names: beige is light tan, cream and khaki; brown is darker wood, chocolate and \
leather tones. Navy, teal and turquoise are blue; maroon and burgundy are red; magenta and \
fuchsia are pink; violet and lavender are purple; olive is green; ivory and off-white are white; \
charcoal is gray."""

PROMPTS: dict[str, str] = {"colors-v1": SYSTEM_PROMPT_V1, "colors-v2": SYSTEM_PROMPT_V2}
SYSTEM_PROMPT = PROMPTS[PROMPT_VERSION]

USER_TEXT = "The product's main photo:"

# Worked examples for the few-shot prompt: 2020 catalog products, one per edge case, never in the
# check set. Their photos are read from `<data_dir>/images/project/<id>.jpg`.
FEW_SHOT_EXAMPLES: tuple[tuple[str, Color | None, Color | None], ...] = (
    ("B07FLWY1DW", "white", "black"),  # two-tone: a panda ride-on toy
    ("B00AEIFXVE", "multicolor", None),  # a set of balloons in five different colors
    ("B00767L8HE", "green", None),  # camouflage in shades of green, with printed words
    ("B007SPR25G", "clear", "yellow"),  # a clear plastic bucket with a yellow handle
    ("B000R4MYIA", "gold", None),  # a metallic foil star: gold, not yellow
    ("0786955570", None, None),  # only the closed board game box is visible
)


class ColorPassError(RuntimeError):
    """A product got no valid answer (bad JSON, a value outside the list, or no answer at all)."""


class ServerUnavailable(RuntimeError):
    """The server can't be reached, refuses the key, or isn't serving the model: stop the run."""


class _Stopped(Exception):
    """A worker gave up waiting to retry because the run is stopping."""


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    color_primary: Color | None
    color_secondary: Color | None


def response_schema() -> dict[str, Any]:
    """The strict JSON schema sent with every request: both fields required, each one of the 16
    colors or null."""

    def nullable_color() -> dict[str, Any]:
        return {"type": ["string", "null"], "enum": [*COLORS, None]}

    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["color_primary", "color_secondary"],
        "properties": {
            "color_primary": nullable_color(),
            "color_secondary": nullable_color(),
        },
    }


def prompt_version(*, few_shot: bool, prompt: str = PROMPT_VERSION, thinking: bool = False) -> str:
    """The value stamped on each row: the prompt's version plus the variant, e.g.
    "colors-v2-zero-shot" (or "colors-v2-zero-shot-thinking" with thinking on)."""
    _check_prompt(prompt)
    return f"{prompt}-{'few' if few_shot else 'zero'}-shot" + ("-thinking" if thinking else "")


def _check_prompt(prompt: str) -> None:
    if prompt not in PROMPTS:
        raise ValueError(f"unknown prompt {prompt!r}; known: {sorted(PROMPTS)}")


def _normalize(primary: Color | None, secondary: Color | None) -> tuple[Color | None, Color | None]:
    """The prompt's rules, enforced: no secondary without a primary, after multicolor, as
    multicolor, or repeating the primary."""
    if primary is None or primary == "multicolor":
        return primary, None
    if secondary in (primary, "multicolor"):
        return primary, None
    return primary, secondary


def parse_answer(content: str | None) -> tuple[Color | None, Color | None]:
    """Validate the model's JSON against the schema on our side, then normalize it."""
    if not content:
        raise ColorPassError("empty answer")
    try:
        answer = _Answer.model_validate_json(content)
    except ValidationError as exc:
        raise ColorPassError(f"answer outside the schema: {content[:200]!r}") from exc
    return _normalize(answer.color_primary, answer.color_secondary)


def _image_part(image: bytes) -> dict[str, Any]:
    # The server ignores the declared type; the catalog photos are JPEG.
    url = "data:image/jpeg;base64," + base64.b64encode(image).decode("ascii")
    return {"type": "image_url", "image_url": {"url": url}}


def _user_turn(image: bytes) -> dict[str, Any]:
    return {"role": "user", "content": [{"type": "text", "text": USER_TEXT}, _image_part(image)]}


def _answer_json(primary: Color | None, secondary: Color | None) -> str:
    return json.dumps({"color_primary": primary, "color_secondary": secondary})


@lru_cache(maxsize=4)
def _example_turns(images_dir: Path) -> tuple[dict[str, Any], ...]:
    turns: list[dict[str, Any]] = []
    for product_id, primary, secondary in FEW_SHOT_EXAMPLES:
        path = images_dir / f"{product_id}.jpg"
        if not path.is_file():
            raise FileNotFoundError(f"few-shot example photo missing: {path}")
        turns.append(_user_turn(path.read_bytes()))
        turns.append({"role": "assistant", "content": _answer_json(primary, secondary)})
    return tuple(turns)


def build_messages(
    image: bytes, *, few_shot: bool, prompt: str = PROMPT_VERSION
) -> list[dict[str, Any]]:
    """The fixed system message, then (few-shot) the worked examples as user/assistant turns, then
    this product's photo. The fixed part comes first so the server reuses its cached prefix."""
    _check_prompt(prompt)
    messages: list[dict[str, Any]] = [{"role": "system", "content": PROMPTS[prompt]}]
    if few_shot:
        examples_dir = get_settings().data_dir / "images" / IMAGE_SUBDIRS["project-2020"]
        messages.extend(_example_turns(examples_dir.resolve()))
    messages.append(_user_turn(image))
    return messages


@dataclass
class _Tally:
    """Counts for the end-of-run summary, shared by the workers."""

    requests: int = 0  # every request sent, retries included
    answers: int = 0  # requests that came back with a response
    invalid: int = 0  # answers outside the schema, cut off, or empty
    server_errors: int = 0  # HTTP 5xx responses
    connection_retries: int = 0  # waits after a timeout or dropped connection
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, **counts: int) -> None:
        with self.lock:
            for name, n in counts.items():
                setattr(self, name, getattr(self, name) + n)


def _wait(seconds: float, stop: threading.Event | None) -> None:
    """Pause before a retry. Raises _Stopped at once if the run is stopping meanwhile."""
    if stop is None:
        time.sleep(seconds)
    elif stop.wait(seconds):
        raise _Stopped


def _send(
    client: ChatClient,
    request: dict[str, Any],
    *,
    product_id: str,
    tally: _Tally,
    stop: threading.Event | None,
) -> Any:
    """One chat completion. A timeout or dropped connection is retried after each wait in
    CONNECTION_RETRY_DELAYS_S, then re-raised: the server isn't coming back by itself."""
    delays = iter(CONNECTION_RETRY_DELAYS_S)
    attempt = 0
    while True:
        attempt += 1
        tally.add(requests=1)
        try:
            response = client.chat.completions.create(**request)
        except openai.APIConnectionError as exc:  # timeouts included
            delay = next(delays, None)
            if delay is None:
                raise
            tally.add(connection_retries=1)
            log.warning(
                "%s: %s on try %d; waiting %.0f s, then retrying",
                product_id,
                type(exc).__name__,
                attempt,
                delay,
            )
            _wait(delay, stop)
            continue
        tally.add(answers=1)
        return response


def _thinking_kwargs(thinking: bool) -> dict[str, Any]:
    if thinking:
        return {
            "extra_body": {"thinking_budget_tokens": THINKING_BUDGET_TOKENS},
            "max_tokens": THINKING_MAX_TOKENS,
        }
    return {"reasoning_effort": "none", "max_tokens": MAX_TOKENS}


def _classify(
    image: bytes,
    client: ChatClient,
    *,
    model: str,
    few_shot: bool,
    prompt: str,
    thinking: bool = False,
    product_id: str = "-",
    tally: _Tally | None = None,
    stop: threading.Event | None = None,
) -> tuple[Color | None, Color | None]:
    """Ask once; a bad answer (schema, cut off, empty) or an HTTP 5xx gets one retry, then
    ColorPassError or the APIStatusError. Timeouts and dropped connections are retried in _send."""
    tally = tally or _Tally()
    request = {
        "model": model,
        "messages": build_messages(image, few_shot=few_shot, prompt=prompt),
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "colors", "strict": True, "schema": response_schema()},
        },
        "temperature": 0,
        **_thinking_kwargs(thinking),
    }
    problem = ""
    for attempt in (1, 2):  # one retry, then flag (Roar's reliability rules)
        try:
            response = _send(client, request, product_id=product_id, tally=tally, stop=stop)
        except openai.APIStatusError as exc:
            if exc.status_code < 500 or attempt == 2:
                raise  # 4xx (401, 413) never heals; a second 5xx fails the product
            tally.add(server_errors=1)
            log.warning(
                "%s: HTTP %d on attempt %d; waiting %.0f s, then retrying once",
                product_id,
                exc.status_code,
                attempt,
                SERVER_ERROR_RETRY_DELAY_S,
            )
            _wait(SERVER_ERROR_RETRY_DELAY_S, stop)
            continue
        choice = response.choices[0] if response.choices else None
        try:
            if choice is None:
                raise ColorPassError("no choices in the response")
            if choice.finish_reason != "stop":
                raise ColorPassError(f"finish_reason={choice.finish_reason}")
            return parse_answer(choice.message.content)
        except ColorPassError as exc:
            tally.add(invalid=1)
            problem = str(exc)
            if attempt == 1:
                log.warning("%s: unusable answer on attempt 1 (%s); retrying once", product_id, exc)
    raise ColorPassError(f"no valid answer after 2 attempts ({problem})")


def classify(
    image: bytes,
    client: ChatClient,
    *,
    model: str,
    few_shot: bool,
    prompt: str = PROMPT_VERSION,
    thinking: bool = False,
) -> tuple[Color | None, Color | None]:
    """One photo's (primary, secondary) colors. Raises ColorPassError after two bad answers, the
    APIStatusError after a 4xx or a second 5xx, and APIConnectionError once the connection retries
    run out."""
    return _classify(
        image, client, model=model, few_shot=few_shot, prompt=prompt, thinking=thinking
    )


def make_client() -> openai.OpenAI:
    """A client for Roar's local server (LAN only), from LI_BASE_URL and LI_API_KEY."""
    settings = get_settings()
    if settings.li_api_key is None:
        raise ServerUnavailable("LI_API_KEY is not set")
    return openai.OpenAI(
        base_url=f"{settings.li_base_url.rstrip('/')}/v1",
        api_key=settings.li_api_key.get_secret_value(),
        timeout=openai.Timeout(REQUEST_TIMEOUT_S, connect=CONNECT_TIMEOUT_S),
        max_retries=0,  # retries are ours: bounded and logged (_send, _classify)
    )


def check_model(client: openai.OpenAI, model: str) -> None:
    """Refuse to start unless the server lists `model` (it may have been switched)."""
    try:
        served = [m.id for m in client.models.list().data]
    except openai.APIError as exc:
        raise ServerUnavailable(f"can't list the server's models: {exc}") from exc
    if model not in served:
        raise ServerUnavailable(f"the server serves {served}, not {model}: ask the PC's owner")


def _read_manifest(manifest: Path) -> list[str]:
    with manifest.open(newline="", encoding="utf-8") as f:
        return [row["product_id"] for row in csv.DictReader(f)]


def _load_done(out: Path, *, model: str, version: str) -> set[str]:
    """IDs already in `out`. Lines that don't parse as a ColorRecord (a run killed mid-write) are
    dropped from the file, so those products are asked again. Rows from another model or prompt
    version are refused: one table holds one model and one prompt."""
    if not out.exists():
        return set()
    kept: list[str] = []
    done: set[str] = set()
    others: set[tuple[str, str]] = set()
    dropped = 0
    for line in out.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = ColorRecord.model_validate_json(line)
        except ValidationError:
            dropped += 1
            continue
        if (record.model, record.prompt_version) != (model, version):
            others.add((record.model, record.prompt_version))
        if record.product_id not in done:
            done.add(record.product_id)
            kept.append(line)
    if others:
        raise ValueError(
            f"{out} holds rows from {sorted(others)}, not ({model}, {version}): "
            "write this run to a new file"
        )
    if dropped:
        log.warning("dropped %d unreadable line(s) from %s; they will be asked again", dropped, out)
        _write_lines(out, kept)
    return done


def _write_lines(path: Path, lines: list[str]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    os.replace(tmp, path)


def _sort_output(out: Path) -> int:
    rows: dict[str, str] = {}
    for line in out.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.setdefault(json.loads(line)["product_id"], line)
    _write_lines(out, [rows[k] for k in sorted(rows)])
    return len(rows)


@dataclass
class _Stats:
    asked: int = 0
    written: int = 0
    failed: list[str] = field(default_factory=list)
    tally: _Tally = field(default_factory=_Tally)


def run_color_pass(
    manifest: Path,
    images_dir: Path,
    out: Path,
    *,
    catalog: Catalog,
    model: str,
    few_shot: bool,
    workers: int = 2,
    limit: int | None = None,
    ids: Collection[str] | None = None,
    client: ChatClient | None = None,
    prompt: str = PROMPT_VERSION,
    thinking: bool = False,
) -> None:
    """Label every product in `manifest` (or only `ids`), skipping IDs already in `out` and
    products without a photo; at most `limit` products this run. Appends one `ColorRecord` JSON
    line per product as it arrives, then sorts `out` by product ID. `prompt` picks a version from
    PROMPTS (default: the current one). Without `client`, connects to Roar's server and checks that
    it serves `model` first."""
    if not 1 <= workers <= MAX_WORKERS:
        raise ValueError(f"workers must be 1 to {MAX_WORKERS} (the server has two slots)")
    wanted = _read_manifest(manifest)
    if ids is not None:
        asked_for = set(ids)
        unknown = asked_for - set(wanted)
        if unknown:
            log.warning("%d ID(s) not in %s, ignored: %s", len(unknown), manifest, sorted(unknown))
        wanted = [pid for pid in wanted if pid in asked_for]
    version = prompt_version(few_shot=few_shot, prompt=prompt, thinking=thinking)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = _load_done(out, model=model, version=version)
    pending = [pid for pid in wanted if pid not in done]
    no_photo = [pid for pid in pending if not (images_dir / f"{pid}.jpg").is_file()]
    missing = set(no_photo)
    todo = [pid for pid in pending if pid not in missing]
    if limit is not None:
        todo = todo[:limit]
    if client is None and todo:
        real_client = make_client()
        check_model(real_client, model)
        client = real_client
    log.info(
        "%s: %d products; %d already done; %d without a photo (skipped); %d to label now "
        "(%s, %s, %d workers)",
        catalog,
        len(wanted),
        len(wanted) - len(pending),
        len(no_photo),
        len(todo),
        model,
        version,
        workers,
    )

    stats = _Stats()
    stop = threading.Event()  # set when the run stops: waiting workers give up at once
    started = time.monotonic()

    def label(product_id: str) -> ColorRecord:
        image = (images_dir / f"{product_id}.jpg").read_bytes()
        primary, secondary = _classify(
            image,
            client,
            model=model,
            few_shot=few_shot,
            prompt=prompt,
            thinking=thinking,
            product_id=product_id,
            tally=stats.tally,
            stop=stop,
        )
        return ColorRecord(
            product_id=product_id,
            color_primary=primary,
            color_secondary=secondary,
            model=model,
            prompt_version=version,
            created_at=datetime.now(UTC),
        )

    consecutive_failures = 0
    queue = iter(todo)
    with out.open("a", encoding="utf-8") as sink, ThreadPoolExecutor(max_workers=workers) as pool:
        running: dict[Future[ColorRecord], str] = {}

        def refill() -> None:
            while len(running) < workers:
                product_id = next(queue, None)
                if product_id is None:
                    return
                running[pool.submit(label, product_id)] = product_id

        refill()
        while running:
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in finished:
                product_id = running.pop(future)
                stats.asked += 1
                try:
                    record = future.result()
                except (openai.APIConnectionError, openai.AuthenticationError) as exc:
                    # Still unreachable after every wait in CONNECTION_RETRY_DELAYS_S, or a bad
                    # key: neither heals by itself. Stop cleanly; the rows written so far stay.
                    stop.set()
                    reason = (
                        "the server refused the key"
                        if isinstance(exc, openai.AuthenticationError)
                        else f"no connection after {len(CONNECTION_RETRY_DELAYS_S) + 1} tries "
                        f"over {sum(CONNECTION_RETRY_DELAYS_S):.0f} s of waiting"
                    )
                    raise ServerUnavailable(
                        f"stopped at {product_id}: {reason} ({type(exc).__name__}: {exc}). "
                        f"{stats.written} rows written this run are saved in {out}; "
                        "re-run the same command to resume"
                    ) from exc
                except _Stopped:
                    continue  # only after stop.set(), which ends the run
                except Exception as exc:  # 5xx twice, bad answers, unreadable photo, anything else
                    stats.failed.append(product_id)
                    consecutive_failures += 1
                    log.warning("%s: no color (%s: %s)", product_id, type(exc).__name__, exc)
                    if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                        stop.set()
                        raise ServerUnavailable(
                            f"{consecutive_failures} failures in a row; stopped at {product_id}. "
                            f"{stats.written} rows written this run are saved in {out}; "
                            "re-run the same command to resume once the cause is fixed"
                        ) from exc
                else:
                    consecutive_failures = 0
                    sink.write(record.model_dump_json() + "\n")
                    sink.flush()
                    stats.written += 1
                if stats.asked % 250 == 0:
                    elapsed = time.monotonic() - started
                    rate = elapsed / stats.asked
                    log.info(
                        "%d/%d asked (%d written, %d failed), %.2f s/product, about %.0f min left",
                        stats.asked,
                        len(todo),
                        stats.written,
                        len(stats.failed),
                        rate,
                        rate * (len(todo) - stats.asked) / 60,
                    )
            refill()

    elapsed = time.monotonic() - started
    total_rows = _sort_output(out) if out.exists() else 0
    tally = stats.tally
    valid_rate = 1 - tally.invalid / tally.answers if tally.answers else 1.0
    log.info(
        "done: %d written, %d failed %s, %d without a photo; %.1f s wall, %.2f s/product; "
        "%d requests, %d answers, %d invalid (%.1f%% valid), %d server errors, %d connection "
        "retries; %s now has %d rows, sorted",
        stats.written,
        len(stats.failed),
        stats.failed[:20],
        len(no_photo),
        elapsed,
        elapsed / stats.asked if stats.asked else 0.0,
        tally.requests,
        tally.answers,
        tally.invalid,
        100 * valid_rate,
        tally.server_errors,
        tally.connection_retries,
        out,
        total_rows,
    )
    if stats.failed:
        log.info("re-run the same command to ask the %d failed products again", len(stats.failed))


app = typer.Typer(add_completion=False, help="The color pass on Roar's local vision model.")


@app.command()
def main(
    catalog: str = typer.Option(..., help="project-2020 or extended-2023"),
    limit: int | None = typer.Option(None, min=1, help="Label at most N products this run"),
    few_shot: bool = typer.Option(
        DEFAULT_FEW_SHOT, "--few-shot/--zero-shot", help="Prompt with or without worked examples"
    ),
    ids_file: Path | None = typer.Option(
        None, exists=True, dir_okay=False, help="Only these product IDs (one per line)"
    ),
    out: Path | None = typer.Option(
        None, help="Output JSONL (default: <data_dir>/enrichment/colors-<catalog>.jsonl)"
    ),
    workers: int = typer.Option(2, min=1, max=MAX_WORKERS, help="Concurrent requests"),
    model: str = typer.Option(DEFAULT_MODEL, help="Model id on the server"),
    prompt: str = typer.Option(PROMPT_VERSION, help=f"Prompt version, one of {', '.join(PROMPTS)}"),
    thinking: bool = typer.Option(
        False, "--thinking/--no-thinking", help="Model thinking (off by default, F18)"
    ),
) -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S"
    )
    for transport in ("httpx", "httpx2"):  # the OpenAI SDK's transports log every request
        logging.getLogger(transport).setLevel(logging.WARNING)
    if catalog not in get_args(Catalog):
        raise typer.BadParameter(f"--catalog must be one of {get_args(Catalog)}")
    settings = get_settings()
    ids = None
    if ids_file is not None:
        ids = [line.strip() for line in ids_file.read_text().splitlines() if line.strip()]
    try:
        run_color_pass(
            MANIFESTS[catalog],
            settings.data_dir / "images" / IMAGE_SUBDIRS[catalog],
            out or settings.data_dir / "enrichment" / f"colors-{catalog}.jsonl",
            catalog=catalog,  # type: ignore[arg-type]
            model=model,
            few_shot=few_shot,
            workers=workers,
            limit=limit,
            ids=ids,
            prompt=prompt,
            thinking=thinking,
        )
    except (ServerUnavailable, ValueError) as exc:
        log.error("%s", exc)
        raise typer.Exit(code=2) from exc


if __name__ == "__main__":
    app()
