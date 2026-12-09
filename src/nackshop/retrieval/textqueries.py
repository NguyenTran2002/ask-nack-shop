"""Shopper-style text queries for the held-out photos, written by a vision model (Retrieval seat).

A text query for the Recall@k study must not be written from the indexed fields (title,
description, category): the test would then measure word matching, not search. A vision model that
sees only a photo, and is told to write what a shopper would type, gives queries that are
independent of the catalog text.

`generate` is the overnight job: it appends one JSON line per photo to a file, skips photos already
there (so a stopped run resumes and nothing is paid for twice), retries rate limits and dropped
connections with backoff, and stops on its own at a cost cap or after repeated hard errors.
"""

import base64
import io
import json
import logging
import time
from collections import deque
from collections.abc import Callable, Mapping
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openai
from PIL import Image

from nackshop.contracts.llm import ChatClient

log = logging.getLogger(__name__)

PROMPT_VERSION = "text-queries-v1"
PROMPT = (
    "You are a shopper in an online store. You have just seen the product in this photo and you "
    "want to find it by typing a short search to the store's assistant.\n"
    "Write that search the way a real shopper would: 4 to 14 words, in your own words, about what "
    "the product is and what you can see of it (type, color, material, style, who or what it is "
    "for). Do not invent a brand, a model number or a size unless it is clearly printed in the "
    "photo. Do not mention the photo.\n"
    "If the photo does not show the product itself (a size chart, a notice, a logo, a plain box, a "
    "banner of text), set shows_product to false and leave the query empty."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "shows_product": {"type": "boolean"},
    },
    "required": ["query", "shows_product"],
    "additionalProperties": False,
}
MAX_SIDE = 768  # photos are shrunk before sending: fewer image tokens, same product
MAX_TOKENS = 200
RETRIES = 6  # backoff retries of one photo (rate limit, server error, dropped connection)
HARD_ERROR_LIMIT = 3  # stop the run after this many photos in a row fail for good


class QueryError(Exception):
    """The model's answer could not be used, or a call kept failing."""


@dataclass(frozen=True)
class Answer:
    query: str
    shows_product: bool


@dataclass
class Summary:
    """What a `generate` run did. `stopped` names why it ended early, or is None."""

    written: int = 0
    skipped: int = 0
    failed: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    stopped: str | None = None


def encode_photo(data: bytes) -> str:
    """The photo as a JPEG data URL, shrunk to at most `MAX_SIDE` pixels on a side."""
    image = Image.open(io.BytesIO(data)).convert("RGB")
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def parse_answer(content: str | None) -> Answer:
    """The model's JSON answer. A photo that does not show the product gets an empty query; a
    photo that does must come with a query."""
    try:
        data = json.loads(content or "")
        query, shows = data["query"], data["shows_product"]
    except (ValueError, KeyError, TypeError) as error:
        raise QueryError(f"not the expected JSON: {(content or '')[:80]!r}") from error
    if not isinstance(query, str) or not isinstance(shows, bool):
        raise QueryError("query must be text and shows_product true or false")
    query = " ".join(query.split())
    if shows and not query:
        raise QueryError("shows_product is true but the query is empty")
    return Answer(query="" if not shows else query, shows_product=shows)


def _request(photo: bytes, model: str) -> dict[str, Any]:
    return {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {"type": "image_url", "image_url": {"url": encode_photo(photo)}},
                ],
            }
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "shopper_query", "strict": True, "schema": SCHEMA},
        },
        "temperature": 0,
        "reasoning_effort": "none",
        "max_tokens": MAX_TOKENS,
    }


def _retryable(error: Exception) -> bool:
    if isinstance(error, openai.APIStatusError):
        return error.status_code == 429 or error.status_code >= 500
    return isinstance(error, openai.APIConnectionError)  # timeouts included


def ask(
    client: ChatClient,
    photo: bytes,
    *,
    model: str,
    routing: Mapping[str, Any] | None = None,
    prices: tuple[float, float] = (0.0, 0.0),
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[Answer, dict[str, float]]:
    """One photo's query, and what the call used: `prompt_tokens`, `completion_tokens`,
    `cost_usd` (the provider's cost when it reports one, else tokens times `prices` per million).
    Rate limits, server errors and dropped connections are retried with backoff; an unusable
    answer gets one more try. Anything else raises."""
    request = _request(photo, model)
    if routing is not None:
        request["extra_body"] = {"provider": dict(routing)}
    unusable = 0
    for attempt in range(RETRIES + 1):
        try:
            response = client.chat.completions.create(**request)
        except openai.OpenAIError as error:
            if not _retryable(error) or attempt == RETRIES:
                raise
            sleep(min(2.0 ** (attempt + 1), 120.0))
            continue
        usage = response.usage
        prompt = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion = int(getattr(usage, "completion_tokens", 0) or 0)
        reported = getattr(usage, "cost", None)
        cost = (
            float(reported)
            if isinstance(reported, int | float) and reported >= 0
            else (prompt * prices[0] + completion * prices[1]) / 1e6
        )
        used = {"prompt_tokens": prompt, "completion_tokens": completion, "cost_usd": cost}
        choice = response.choices[0] if response.choices else None
        try:
            if choice is None or choice.finish_reason != "stop":
                raise QueryError(f"finish_reason={choice.finish_reason if choice else 'none'}")
            return parse_answer(choice.message.content), used
        except QueryError:
            unusable += 1
            if unusable == 2:
                raise
            sleep(1.0)
    raise QueryError("no answer")  # unreachable: the loop raises or returns


def done_ids(out: Path) -> set[str]:
    """The photo IDs already in the output file."""
    if not out.exists():
        return set()
    return {json.loads(line)["id"] for line in out.read_text().splitlines() if line.strip()}


def generate(
    photos: Mapping[str, Path],
    client: ChatClient,
    *,
    model: str,
    out: Path,
    workers: int = 4,
    max_cost_usd: float = 5.0,
    routing: Mapping[str, Any] | None = None,
    prices: tuple[float, float] = (0.0, 0.0),
    sleep: Callable[[float], None] = time.sleep,
) -> Summary:
    """Write a query for each photo (`id -> file`) not already in `out`, `workers` at a time.

    A line is `{id, query, shows_product, model, prompt, prompt_tokens, completion_tokens,
    cost_usd}`. Stops, keeping what is written, once the run's cost passes `max_cost_usd` or
    `HARD_ERROR_LIMIT` photos in a row fail for good (a wrong key or an unavailable model); calls
    already running finish first, so the cost can pass the cap by up to `workers - 1` calls. A
    photo that fails is left out of the file, so a later run tries it again."""
    summary = Summary()
    already = done_ids(out)
    todo = deque((pid, path) for pid, path in sorted(photos.items()) if pid not in already)
    summary.skipped = len(photos) - len(todo)
    out.parent.mkdir(parents=True, exist_ok=True)

    def work(pid: str, path: Path) -> tuple[str, Answer, dict[str, float]]:
        answer, used = ask(
            client, path.read_bytes(), model=model, routing=routing, prices=prices, sleep=sleep
        )
        return pid, answer, used

    hard_in_a_row = 0
    pending: dict[Future, str] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool, out.open("a") as sink:
        while todo or pending:
            while todo and not summary.stopped and len(pending) < workers:
                pid, path = todo.popleft()
                pending[pool.submit(work, pid, path)] = pid
            if not pending:
                break
            finished, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in finished:
                pid = pending.pop(future)
                try:
                    _, answer, used = future.result()
                except Exception as error:  # noqa: BLE001 - one photo must not end the run
                    summary.failed += 1
                    hard_in_a_row += 1
                    log.warning("%s: %s: %s", pid, type(error).__name__, error)
                    if hard_in_a_row >= HARD_ERROR_LIMIT and not summary.stopped:
                        summary.stopped = f"{HARD_ERROR_LIMIT} failures in a row"
                    continue
                hard_in_a_row = 0
                row = {
                    "id": pid,
                    "query": answer.query,
                    "shows_product": answer.shows_product,
                    "model": model,
                    "prompt": PROMPT_VERSION,
                    **used,
                }
                sink.write(json.dumps(row) + "\n")
                sink.flush()
                summary.written += 1
                summary.prompt_tokens += int(used["prompt_tokens"])
                summary.completion_tokens += int(used["completion_tokens"])
                summary.cost_usd += used["cost_usd"]
                if summary.cost_usd >= max_cost_usd and not summary.stopped:
                    summary.stopped = f"cost cap ${max_cost_usd:.2f} reached"
            if summary.stopped:
                todo.clear()  # let the calls already running finish, start no more
    return summary
