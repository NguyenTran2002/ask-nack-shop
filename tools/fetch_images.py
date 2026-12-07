# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx>=0.28", "pillow>=11"]
# ///
"""Download one photo per product from a manifest, politely and resumably.

Usage (from the repo root):

    uv run tools/fetch_images.py --manifest <csv> --out <dir> [--concurrency 4]
                                 [--offset M] [--limit K] [--progress-every 250]
                                 [--stats-json <path>]

The manifest is a CSV with at least `product_id` and `main_image_url` columns (others are
ignored); `--offset`/`--limit` select a slice of its rows, in file order. Each photo is saved
as `<out>/<product_id>.jpg`.

- Resumable: a product whose file already exists and starts like a JPEG is skipped. Files are
  written to a temporary name and renamed, so a file that exists is complete.
- Validated: HTTP 200, a decodable image of at least MIN_BYTES. JPEG bytes are kept as served;
  any other image format is converted to JPEG with Pillow and counted.
- Polite: at most 8 requests in flight, a generic User-Agent, timeouts, bounded retries with
  exponential backoff and jitter on 429, 5xx, timeouts and connection errors, `Retry-After`
  honored. Trouble also widens a shared gap between requests (it narrows again on success), and
  the run stops, resumably, if half of the last 50 attempts were trouble.
- Bookkeeping in `<out>`: `checksums.tsv` (`product_id, sha256, bytes`, one line per saved file,
  never repeated) and `failures.tsv` (`product_id, url, reason, attempts`, the last failure of
  each product not yet saved). Both are appended during the run and rewritten sorted at the end.
  A lock file keeps two runs out of the same folder.

Exit status: 0 all fetched, 1 some products failed, 2 stopped early (errors spiked), 130 Ctrl-C.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import io
import json
import math
import os
import random
import re
import sys
import tempfile
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
from PIL import Image, UnidentifiedImageError

try:  # POSIX; on Windows the run goes ahead without the lock
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

MAX_CONCURRENCY = 8
USER_AGENT = "Mozilla/5.0 (compatible; catalog-image-fetch/1.0)"
HEADERS = {"User-Agent": USER_AGENT, "Accept": "image/jpeg,image/*;q=0.8"}
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
MAX_REDIRECTS = 5

JPEG_MAGIC = b"\xff\xd8\xff"
JPEG_FORMATS = {"JPEG", "MPO"}  # MPO: multi-picture JPEG, plain JPEG to every reader
MIN_BYTES = 512  # smaller than any real photo; catches empty bodies, error text, tracking pixels
MAX_BYTES = 20 * 1024 * 1024
CONVERT_QUALITY = 95

MAX_ATTEMPTS = 5
BACKOFF_BASE = 1.0  # seconds; ceiling doubles per failed attempt: 1, 2, 4, 8, ...
BACKOFF_CAP = 60.0
RETRY_AFTER_CAP = 600.0
TROUBLE_STATUSES = {408, 425, 429, 500, 502, 503, 504}  # plus every other 5xx
WINDOW_SIZE = 50
WINDOW_THRESHOLD = 0.5

PRODUCT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
CHECKSUM_COLUMNS = ("product_id", "sha256", "bytes")
FAILURE_COLUMNS = ("product_id", "url", "reason", "attempts")
LOCK_NAME = ".fetch_images.lock"
TMP_SUFFIX = ".tmp"


# --- validation ------------------------------------------------------------------------------


class InvalidImage(Exception):
    def __init__(self, reason: str, retryable: bool = False):
        super().__init__(reason)
        self.reason = reason
        self.retryable = retryable


def looks_like_jpeg(data: bytes) -> bool:
    return data[:3] == JPEG_MAGIC


def validate_image(data: bytes) -> tuple[bytes, bool]:
    """Check a response body; return (JPEG bytes to save, converted?).

    JPEG bytes are returned unchanged after a full decode; another image format is converted
    to JPEG. Raises InvalidImage for small, non-image or undecodable bodies.
    """
    if len(data) < MIN_BYTES:
        raise InvalidImage("too_small")
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()  # a full decode: truncated or corrupt data raises here
            if looks_like_jpeg(data) and image.format in JPEG_FORMATS:
                return data, False
            return to_jpeg(image), True
    except Image.DecompressionBombError:
        raise InvalidImage("decompression_bomb") from None
    except UnidentifiedImageError:
        raise InvalidImage("not_an_image") from None
    except (OSError, SyntaxError, ValueError):
        raise InvalidImage("corrupt_image", retryable=True) from None


def to_jpeg(image: Image.Image) -> bytes:
    """Encode the first frame as RGB JPEG; transparency is flattened onto white."""
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.getchannel("A"))
    else:
        flat = image.convert("RGB")
    out = io.BytesIO()
    flat.save(out, format="JPEG", quality=CONVERT_QUALITY)
    return out.getvalue()


def is_valid_existing(path: Path) -> bool:
    """A saved file counts as done if it is big enough and starts like a JPEG.

    Files are renamed into place only after a full decode, so this cheap check is enough.
    """
    try:
        if path.stat().st_size < MIN_BYTES:
            return False
        with path.open("rb") as handle:
            return looks_like_jpeg(handle.read(3))
    except OSError:
        return False


# --- retries and pacing ----------------------------------------------------------------------


def is_trouble_status(status: int) -> bool:
    """Statuses worth a retry, and a sign the server wants us to slow down."""
    return status in TROUBLE_STATUSES or 500 <= status < 600


def backoff_delay(
    failed_attempts: int,
    rand: Callable[[], float] = random.random,
    base: float = BACKOFF_BASE,
    cap: float = BACKOFF_CAP,
) -> float:
    """Exponential backoff with equal jitter: between half and all of min(cap, base * 2^(n-1))."""
    ceiling = min(cap, base * 2 ** (max(failed_attempts, 1) - 1))
    return ceiling / 2 + rand() * ceiling / 2


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Seconds to wait from a Retry-After header (delta-seconds or HTTP date), or None."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - (now or datetime.now(UTC))).total_seconds())


def retry_delay(
    failed_attempts: int, retry_after: float | None, rand: Callable[[], float] = random.random
) -> float:
    """The wait before the next attempt: the backoff, or Retry-After (capped) if longer."""
    delay = backoff_delay(failed_attempts, rand)
    if retry_after is not None:
        delay = max(delay, min(retry_after, RETRY_AFTER_CAP))
    return delay


@dataclass
class Pacer:
    """A gap between request starts, shared by all workers.

    Zero while things go well. Each sign of trouble doubles it (from `step`, up to `ceiling`);
    each success shrinks it by `decay` until it drops below `floor` and returns to zero. A
    Retry-After pauses every worker.
    """

    step: float = 0.5
    ceiling: float = 10.0
    decay: float = 0.8
    floor: float = 0.05
    interval: float = 0.0
    next_start: float = 0.0
    paused_until: float = 0.0

    def reserve(self, now: float) -> float:
        """Book the next start slot; return how long to wait for it."""
        start = max(now, self.next_start, self.paused_until)
        self.next_start = start + self.interval
        return start - now

    def on_success(self) -> None:
        self.interval *= self.decay
        if self.interval < self.floor:
            self.interval = 0.0

    def on_trouble(self, now: float, retry_after: float | None = None) -> None:
        self.interval = min(self.ceiling, max(self.step, self.interval * 2))
        if retry_after:
            self.paused_until = max(self.paused_until, now + min(retry_after, RETRY_AFTER_CAP))


@dataclass
class ErrorWindow:
    """The last `size` attempts; trips when at least `threshold` of a full window were trouble."""

    size: int = WINDOW_SIZE
    threshold: float = WINDOW_THRESHOLD
    events: deque = field(default_factory=deque)

    def add(self, trouble: bool) -> None:
        self.events.append(trouble)
        while len(self.events) > self.size:
            self.events.popleft()

    @property
    def tripped(self) -> bool:
        return len(self.events) >= self.size and sum(self.events) >= self.threshold * self.size


# --- bookkeeping -----------------------------------------------------------------------------


def _clean(value: object) -> str:
    return re.sub(r"[\t\r\n]+", " ", str(value))


class Ledger:
    """A TSV keyed by its first column: header row, appended line by line, last line wins.

    `record` skips a line identical to the current entry, so resumed runs never repeat one.
    `compact` rewrites the file atomically: one line per key, sorted by key.
    """

    def __init__(self, path: Path, columns: tuple[str, ...]):
        self.path = path
        self.columns = columns
        self.entries: dict[str, tuple[str, ...]] = {}
        if path.exists():
            with path.open(encoding="utf-8", newline="") as handle:
                for line in handle.read().splitlines():
                    parts = line.split("\t")
                    if len(parts) != len(columns) or tuple(parts) == columns:
                        continue
                    self.entries[parts[0]] = tuple(parts[1:])

    def __contains__(self, key: str) -> bool:
        return key in self.entries

    def get(self, key: str) -> tuple[str, ...] | None:
        return self.entries.get(key)

    def record(self, key: str, *values: object) -> bool:
        row = tuple(_clean(v) for v in values)
        if len(row) != len(self.columns) - 1:
            raise ValueError(f"expected {len(self.columns) - 1} values, got {len(row)}")
        if self.entries.get(key) == row:
            return False
        new_file = not self.path.exists() or self.path.stat().st_size == 0
        with self.path.open("a", encoding="utf-8", newline="") as handle:
            if new_file:
                handle.write("\t".join(self.columns) + "\n")
            handle.write("\t".join((_clean(key), *row)) + "\n")
        self.entries[key] = row
        return True

    def discard(self, key: str) -> None:
        self.entries.pop(key, None)

    def render(self) -> str:
        lines = ["\t".join(self.columns)]
        lines += ["\t".join((key, *self.entries[key])) for key in sorted(self.entries)]
        return "\n".join(lines) + "\n"

    def compact(self) -> None:
        if not self.entries and not self.path.exists():
            return
        tmp = self.path.with_name(f".{self.path.name}{TMP_SUFFIX}")
        tmp.write_text(self.render(), encoding="utf-8", newline="")
        os.replace(tmp, self.path)


def save_atomic(out_dir: Path, product_id: str, data: bytes) -> Path:
    """Write `<out_dir>/<product_id>.jpg` through a temporary file and a rename."""
    target = out_dir / f"{product_id}.jpg"
    fd, tmp = tempfile.mkstemp(dir=out_dir, prefix=f".{product_id}.", suffix=TMP_SUFFIX)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return target


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- the manifest ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Job:
    product_id: str
    url: str


def read_manifest(path: Path, offset: int = 0, limit: int | None = None) -> tuple[list[Job], int]:
    """The slice [offset, offset + limit) of the manifest rows, and the manifest's row count.

    Raises ValueError for missing columns or an ID that is not safe as a file name. A repeated
    ID keeps its first row.
    """
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = {"product_id", "main_image_url"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path} lacks column(s): {', '.join(sorted(missing))}")
        rows = [
            (row["product_id"].strip(), (row["main_image_url"] or "").strip()) for row in reader
        ]
    bad = [pid for pid, _ in rows if not PRODUCT_ID.fullmatch(pid)]
    if bad:
        raise ValueError(f"{len(bad)} product IDs are not safe file names, e.g. {bad[:3]}")
    end = None if limit is None else offset + limit
    jobs, seen = [], set()
    for pid, url in rows[offset:end]:
        if pid not in seen:
            seen.add(pid)
            jobs.append(Job(pid, url))
    return jobs, len(rows)


# --- the run ---------------------------------------------------------------------------------


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..100), or None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


@dataclass
class Stats:
    manifest_rows: int = 0
    jobs: int = 0
    no_photo: int = 0
    already_had: int = 0
    to_fetch: int = 0
    downloaded: int = 0
    converted: int = 0
    failed: int = 0
    requests: int = 0
    retries: int = 0
    redirects: int = 0
    timeouts: int = 0
    connection_errors: int = 0
    statuses: Counter = field(default_factory=Counter)
    failure_reasons: Counter = field(default_factory=Counter)
    bytes_saved: int = 0
    latencies: list[float] = field(default_factory=list)  # successful downloads, start to last byte
    stopped: str = ""

    def as_dict(self, elapsed: float, concurrency: int) -> dict:
        per_image = self.bytes_saved / self.downloaded if self.downloaded else None
        return {
            "concurrency": concurrency,
            "manifest_rows": self.manifest_rows,
            "jobs": self.jobs,
            "no_photo": self.no_photo,
            "already_had": self.already_had,
            "to_fetch": self.to_fetch,
            "downloaded": self.downloaded,
            "converted_to_jpeg": self.converted,
            "failed": self.failed,
            "failure_reasons": dict(self.failure_reasons),
            "requests": self.requests,
            "retries": self.retries,
            "redirects": self.redirects,
            "statuses": {str(k): v for k, v in sorted(self.statuses.items())},
            "timeouts": self.timeouts,
            "connection_errors": self.connection_errors,
            "elapsed_s": round(elapsed, 2),
            "images_per_s": round(self.downloaded / elapsed, 2) if elapsed > 0 else None,
            "latency_p50_s": _round(percentile(self.latencies, 50)),
            "latency_p95_s": _round(percentile(self.latencies, 95)),
            "bytes_saved": self.bytes_saved,
            "bytes_per_image": round(per_image) if per_image else None,
            "stopped": self.stopped,
        }


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


class Attempt(Exception):
    """A failed attempt: reason, whether to retry, whether it signals overload."""

    def __init__(
        self, reason: str, retryable: bool, trouble: bool, retry_after: float | None = None
    ):
        super().__init__(reason)
        self.reason, self.retryable, self.trouble, self.retry_after = (
            reason,
            retryable,
            trouble,
            retry_after,
        )


class Fetcher:
    def __init__(
        self,
        out_dir: Path,
        concurrency: int,
        max_attempts: int,
        progress_every: int,
        checksums: Ledger,
        failures: Ledger,
        stats: Stats,
    ):
        self.out_dir = out_dir
        self.concurrency = concurrency
        self.max_attempts = max_attempts
        self.progress_every = progress_every
        self.checksums = checksums
        self.failures = failures
        self.stats = stats
        self.pacer = Pacer()
        self.window = ErrorWindow()
        self.stop = asyncio.Event()
        self.started = time.monotonic()
        self.processed = 0

    async def run(self, jobs: list[Job], transport: httpx.AsyncBaseTransport | None = None) -> None:
        """Fetch the jobs with `concurrency` workers. `transport` is for tests."""
        queue: asyncio.Queue[Job] = asyncio.Queue()
        for job in jobs:
            queue.put_nowait(job)
        limits = httpx.Limits(
            max_connections=self.concurrency, max_keepalive_connections=self.concurrency
        )
        async with httpx.AsyncClient(
            headers=HEADERS,
            timeout=TIMEOUT,
            limits=limits,
            transport=transport,
            follow_redirects=True,
            max_redirects=MAX_REDIRECTS,
        ) as client:
            await asyncio.gather(*(self._worker(client, queue) for _ in range(self.concurrency)))

    async def _worker(self, client: httpx.AsyncClient, queue: asyncio.Queue[Job]) -> None:
        while not self.stop.is_set():
            try:
                job = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            await self._fetch(client, job)
            self.processed += 1
            if self.progress_every and self.processed % self.progress_every == 0:
                self.progress()

    async def _fetch(self, client: httpx.AsyncClient, job: Job) -> None:
        if not job.url.startswith(("https://", "http://")):
            self._fail(job, "bad_url", 0)
            return
        attempts = 0
        while True:
            wait = self.pacer.reserve(time.monotonic())
            if wait > 0:
                await asyncio.sleep(wait)
            if self.stop.is_set():
                return  # left for the next run, not recorded as a failure
            attempts += 1
            self.stats.requests += 1
            started = time.monotonic()
            try:
                body = await self._get(client, job.url)
                latency = time.monotonic() - started
                try:
                    data, converted = await asyncio.to_thread(validate_image, body)
                except InvalidImage as e:
                    raise Attempt(e.reason, e.retryable, trouble=False) from None
                await asyncio.to_thread(save_atomic, self.out_dir, job.product_id, data)
            except Attempt as e:
                self.window.add(e.trouble)
                if e.trouble:
                    self.pacer.on_trouble(time.monotonic(), e.retry_after)
                if self.window.tripped and not self.stop.is_set():
                    self.stats.stopped = (
                        f"{sum(self.window.events)} of the last {self.window.size} "
                        "attempts failed with signs of overload; resume later"
                    )
                    self.stop.set()
                if not e.retryable or attempts >= self.max_attempts or self.stop.is_set():
                    self._fail(job, e.reason, attempts)
                    return
                self.stats.retries += 1
                await asyncio.sleep(retry_delay(attempts, e.retry_after))
                continue
            self.window.add(False)
            self.pacer.on_success()
            self.checksums.record(job.product_id, hashlib.sha256(data).hexdigest(), len(data))
            self.failures.discard(job.product_id)
            self.stats.downloaded += 1
            self.stats.converted += converted
            self.stats.bytes_saved += len(data)
            self.stats.latencies.append(latency)
            return

    async def _get(self, client: httpx.AsyncClient, url: str) -> bytes:
        """GET the URL; return the body of a 200 or raise Attempt."""
        try:
            async with client.stream("GET", url) as response:
                self.stats.statuses[response.status_code] += 1
                self.stats.redirects += len(response.history)
                if response.status_code != 200:
                    trouble = is_trouble_status(response.status_code)
                    raise Attempt(
                        f"http_{response.status_code}",
                        retryable=trouble,
                        trouble=trouble or response.status_code == 403,
                        retry_after=parse_retry_after(response.headers.get("retry-after")),
                    )
                chunks, size = [], 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise Attempt("too_large", retryable=False, trouble=False)
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.TimeoutException:
            self.stats.timeouts += 1
            raise Attempt("timeout", retryable=True, trouble=True) from None
        except httpx.TransportError as e:
            self.stats.connection_errors += 1
            raise Attempt(
                f"connection_error:{type(e).__name__}", retryable=True, trouble=True
            ) from None
        except httpx.HTTPError as e:  # e.g. too many redirects
            raise Attempt(
                f"http_error:{type(e).__name__}", retryable=False, trouble=False
            ) from None

    def _fail(self, job: Job, reason: str, attempts: int) -> None:
        self.failures.record(job.product_id, job.url, reason, attempts)
        self.stats.failed += 1
        self.stats.failure_reasons[reason] += 1

    def progress(self) -> None:
        s, elapsed = self.stats, time.monotonic() - self.started
        rate = s.downloaded / elapsed if elapsed > 0 else 0.0
        gap = f", gap {self.pacer.interval:.2f} s" if self.pacer.interval else ""
        print(
            f"[{elapsed:7.1f} s] {self.processed:,}/{s.to_fetch:,} | done {s.downloaded:,} | "
            f"skipped {s.already_had:,} | no photo {s.no_photo:,} | failed {s.failed:,} | "
            f"{rate:.1f} images/s | {s.bytes_saved / 1e6:.1f} MB{gap}",
            flush=True,
        )


def plan(
    jobs: list[Job], out_dir: Path, checksums: Ledger, failures: Ledger, stats: Stats
) -> list[Job]:
    """Sort jobs into no photo, already saved (checksum line added if missing) and to fetch."""
    todo = []
    for job in jobs:
        if not job.url:
            stats.no_photo += 1
            continue
        path = out_dir / f"{job.product_id}.jpg"
        if is_valid_existing(path):
            stats.already_had += 1
            if job.product_id not in checksums:
                checksums.record(job.product_id, sha256_file(path), path.stat().st_size)
            failures.discard(job.product_id)
            continue
        todo.append(job)
    stats.to_fetch = len(todo)
    return todo


def acquire_lock(out_dir: Path):
    handle = (out_dir / LOCK_NAME).open("w")
    if fcntl is not None:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(f"Another fetch_images run is using {out_dir}; wait for it to finish.")
    return handle


def remove_stale_temp_files(out_dir: Path) -> int:
    stale = [p for p in out_dir.glob(f".*{TMP_SUFFIX}") if p.is_file()]
    for path in stale:
        path.unlink(missing_ok=True)
    return len(stale)


def summarize(stats: Stats, elapsed: float) -> str:
    s = stats
    p50, p95 = percentile(s.latencies, 50), percentile(s.latencies, 95)
    latency = f"latency p50 {p50:.2f} s, p95 {p95:.2f} s" if p50 is not None else "no downloads"
    per_image = f" ({s.bytes_saved / s.downloaded / 1024:.1f} KB/image)" if s.downloaded else ""
    other = {k: v for k, v in sorted(s.statuses.items()) if k != 200}
    rate = s.downloaded / elapsed if elapsed > 0 else 0.0
    server_errors = sum(v for k, v in s.statuses.items() if k >= 500)
    lines = [
        (
            f"Finished in {elapsed:.1f} s: {s.jobs:,} products | downloaded {s.downloaded:,} "
            f"(converted to JPEG {s.converted}) | already had {s.already_had:,} "
            f"| no photo {s.no_photo:,} | failed {s.failed:,}"
        ),
        f"Throughput {rate:.2f} images/s, {s.bytes_saved / 1e6:.2f} MB{per_image} | {latency}",
        (
            f"Requests {s.requests:,}: retries {s.retries}, redirects {s.redirects}, "
            f"429s {s.statuses.get(429, 0)}, 5xx {server_errors}, timeouts {s.timeouts}, "
            f"connection errors {s.connection_errors}, other statuses {other or 'none'}"
        ),
    ]
    if s.failure_reasons:
        reasons = ", ".join(f"{k} {v}" for k, v in s.failure_reasons.most_common())
        lines.append(f"Failures by reason: {reasons} (details in failures.tsv)")
    if s.stopped:
        lines.append(f"STOPPED EARLY: {s.stopped}. Run the same command again to resume.")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--concurrency",
        type=int,
        default=4,
        choices=range(1, MAX_CONCURRENCY + 1),
        metavar=f"1..{MAX_CONCURRENCY}",
    )
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--max-attempts", type=int, default=MAX_ATTEMPTS, choices=range(1, 11), metavar="1..10"
    )
    parser.add_argument("--progress-every", type=int, default=250)
    parser.add_argument("--stats-json", type=Path, help="also write the run's numbers as JSON")
    args = parser.parse_args(argv)
    if args.offset < 0 or (args.limit is not None and args.limit < 0):
        parser.error("--offset and --limit must not be negative")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        jobs, manifest_rows = read_manifest(args.manifest, args.offset, args.limit)
    except (OSError, ValueError) as e:
        sys.exit(f"Cannot read the manifest: {e}")
    args.out.mkdir(parents=True, exist_ok=True)
    lock = acquire_lock(args.out)
    stale = remove_stale_temp_files(args.out)

    checksums = Ledger(args.out / "checksums.tsv", CHECKSUM_COLUMNS)
    failures = Ledger(args.out / "failures.tsv", FAILURE_COLUMNS)
    stats = Stats(manifest_rows=manifest_rows, jobs=len(jobs))
    todo = plan(jobs, args.out, checksums, failures, stats)
    end = manifest_rows if args.limit is None else min(manifest_rows, args.offset + args.limit)
    print(
        f"Manifest {args.manifest.name}: {manifest_rows:,} rows; rows {args.offset:,}-{end:,} "
        f"give {len(jobs):,} products | already have {stats.already_had:,} "
        f"| no photo {stats.no_photo:,} | to fetch {stats.to_fetch:,} "
        f"at concurrency {args.concurrency}"
        + (f" | removed {stale} stale temp files" if stale else ""),
        flush=True,
    )

    fetcher = Fetcher(
        args.out,
        args.concurrency,
        args.max_attempts,
        args.progress_every,
        checksums,
        failures,
        stats,
    )
    status = 0
    try:
        asyncio.run(fetcher.run(todo))
    except KeyboardInterrupt:
        stats.stopped = "interrupted"
        status = 130
    finally:
        checksums.compact()
        failures.compact()
        elapsed = time.monotonic() - fetcher.started
        print(summarize(stats, elapsed), flush=True)
        if args.stats_json:
            args.stats_json.parent.mkdir(parents=True, exist_ok=True)
            args.stats_json.write_text(
                json.dumps(stats.as_dict(elapsed, args.concurrency), indent=2) + "\n"
            )
        lock.close()
    if status:
        return status
    if stats.stopped:
        return 2
    return 1 if stats.failed else 0


if __name__ == "__main__":
    sys.exit(main())
