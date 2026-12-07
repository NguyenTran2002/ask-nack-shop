# /// script
# requires-python = ">=3.12"
# dependencies = ["orjson>=3.10", "pyarrow>=18"]
# ///
"""Select the 2023 extended range: run once, deterministic, then locked (ARCHITECTURE.md 4.2).

Streams every physical-goods item-metadata file of Amazon Reviews 2023 (pinned revision) over
HTTP, line by line (nothing is saved whole and the Hugging Face cache is never used), and picks
75,000 products by the locked rules below.

Usage, from the repo root:

    uv run manifests/select_extended_2023.py                  # the real run (about 76 GB)
    uv run manifests/select_extended_2023.py \\
        --departments All_Beauty,Appliances --total 2000 --cap-share 0.6 \\
        --work-dir /tmp/sel/work --out-dir /tmp/sel/out        # a dry run

A dry run (any of --departments, --total, --cap-share, --floor) must name its own --work-dir and
--out-dir, so it can never write the real checkpoints or outputs. Re-running resumes: departments
with a valid done marker in the work dir are skipped; a department that died part-way restarts
from byte zero, and a dropped connection inside a department resumes with an HTTP Range request.

Rules (version RULES_VERSION; every constant is pinned below):

1. Departments: physical goods only (INCLUDED_DEPARTMENTS). The tree must list exactly
   INCLUDED_DEPARTMENTS + EXCLUDED_DEPARTMENTS, or the run fails.
2. Eligible: product ID = `parent_asin` (10 characters, A-Z and 0-9); a non-blank `title`; a usable
   main photo (rule 3); a price that parses to a positive number (see `parse_price`); the ID is not
   in the 2020 project catalog (ASIN from `/dp/<ASIN>` in its `Product Url`).
3. Main photo: the first `images` entry whose `variant` is "MAIN", else the first entry; its URL is
   that entry's `large` (missing or blank: no usable photo).
4. Rank within a department: `rating_number` descending (missing = 0), then product ID ascending.
5. Quotas: see `allocate`. Weight = eligible products with 1,000+ ratings; available = eligible
   products; both counted after rule 6.
6. Duplicates: a product eligible in several department files belongs to the alphabetically first
   (Python string order) of them; within one file the first eligible occurrence is kept.
   Departments are streamed in that order, so later ones skip IDs an earlier one already owns.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import heapq
import http.client
import io
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path

import orjson

# --------------------------------------------------------------------------------------------
# Pinned constants
# --------------------------------------------------------------------------------------------

RULES_VERSION = "extended-2023-selection/1"

DATASET = "McAuley-Lab/Amazon-Reviews-2023"
REVISION = "2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e"
META_DIR = "raw/meta_categories"
TREE_URL = f"https://huggingface.co/api/datasets/{DATASET}/tree/{REVISION}/{META_DIR}"
RESOLVE_URL = f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}/{META_DIR}/{{file}}"
USER_AGENT = "nack-shop-selection/1 (python-urllib)"

INCLUDED_DEPARTMENTS: tuple[str, ...] = (
    "All_Beauty",
    "Amazon_Fashion",
    "Appliances",
    "Arts_Crafts_and_Sewing",
    "Automotive",
    "Baby_Products",
    "Beauty_and_Personal_Care",
    "Cell_Phones_and_Accessories",
    "Clothing_Shoes_and_Jewelry",
    "Electronics",
    "Grocery_and_Gourmet_Food",
    "Handmade_Products",
    "Health_and_Household",
    "Health_and_Personal_Care",
    "Home_and_Kitchen",
    "Industrial_and_Scientific",
    "Musical_Instruments",
    "Office_Products",
    "Patio_Lawn_and_Garden",
    "Pet_Supplies",
    "Sports_and_Outdoors",
    "Tools_and_Home_Improvement",
    "Toys_and_Games",
)
EXCLUDED_DEPARTMENTS: tuple[str, ...] = (
    "Books",
    "CDs_and_Vinyl",
    "Digital_Music",
    "Gift_Cards",
    "Kindle_Store",
    "Magazine_Subscriptions",
    "Movies_and_TV",
    "Software",
    "Subscription_Boxes",
    "Video_Games",
    "Unknown",
)
assert not set(INCLUDED_DEPARTMENTS) & set(EXCLUDED_DEPARTMENTS)
assert list(INCLUDED_DEPARTMENTS) == sorted(INCLUDED_DEPARTMENTS)

TOTAL = 75_000
CAP_SHARE = Fraction(3, 20)  # 15% of the total: 11,250 at 75,000
FLOOR = 500
WEIGHT_MIN_RATINGS = 1_000
CANDIDATES_PER_DEPARTMENT = 13_000  # kept per department; must be >= the cap

PROJECT_2020_RELPATH = "data/raw/2020/0000.parquet"
PROJECT_2020_SHA256 = "e35c8d88821860cbd3ddd8108f5f626265f68f475c56134df28f1767c62e4567"
PROJECT_2020_ROWS = 10_002
PROJECT_2020_UNIQUE_ASINS = 10_001
PROJECT_2020_URL_COLUMN = "Product Url"

ASIN_RE = re.compile(r"[A-Z0-9]{10}")
DP_ASIN_RE = re.compile(r"/dp/([A-Z0-9]{10})")
# A string price is accepted only when it is one plain amount: optional "$", digits with optional
# comma thousands separators, optional decimals. "from 24.24", "—", ranges and words are rejected.
PRICE_STRING_RE = re.compile(r"\$?\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)")
PRICE_RULE = (
    "Eligible price: a JSON number (not a boolean) that is finite and > 0, or a string that is "
    "exactly one plain amount (optional '$', digits with optional comma thousands separators, "
    "optional decimals) and > 0. Rejected: null, 0 or negative, 'None', '', '—', 'from <amount>', "
    "ranges, anything else."
)
PHOTO_RULE = (
    "The first images entry whose variant is 'MAIN', else the first entry; URL = its 'large' "
    "field; missing or blank 'large' = no usable photo."
)
RANK_RULE = "rating_number descending (missing = 0), then product ID ascending"
DEDUPE_RULE = (
    "A product eligible in several department files belongs to the alphabetically first "
    "(Python string order) of them; within a file the first eligible occurrence is kept. "
    "Weights and available counts are taken after this."
)
REJECTION_ORDER = ("no_id", "no_title", "no_photo", "no_price", "in_2020")

HTTP_CHUNK_BYTES = 4 * 1024 * 1024
HTTP_TIMEOUT_S = 60
HTTP_MAX_CONSECUTIVE_FAILURES = 10
HTTP_BACKOFF_S = (2, 4, 8, 16, 30, 60, 120, 120, 120, 120)
PROGRESS_EVERY_S = 15.0
RAW_GZIP_LEVEL = 9

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WORK_DIR = REPO_ROOT / "data/raw/2023/selection-work"
DEFAULT_MANIFEST_DIR = REPO_ROOT / "manifests"
DEFAULT_RAW_DIR = REPO_ROOT / "data/raw/2023"
MANIFEST_NAME = "extended-2023.csv"
SUMMARY_NAME = "extended-2023-summary.json"
RAW_NAME = "extended-2023-raw.jsonl.gz"
MANIFEST_HEADER = ("product_id", "department", "rating_number", "main_image_url")


# --------------------------------------------------------------------------------------------
# Field rules (pure)
# --------------------------------------------------------------------------------------------


def parse_price(value: object) -> float | None:
    """The price as a positive number, or None when the record has no usable price (PRICE_RULE)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) and number > 0 else None
    if isinstance(value, str):
        match = PRICE_STRING_RE.fullmatch(value.strip())
        if match:
            number = float(match.group(1).replace(",", ""))
            return number if math.isfinite(number) and number > 0 else None
    return None


def price_shape(value: object) -> str:
    """A coarse label for how a raw `price` value looks, for the summary's tallies."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number_positive" if parse_price(value) is not None else "number_not_positive"
    if isinstance(value, str):
        s = value.strip()
        if s == "":
            return "string_empty"
        if s == "None":
            return "string_None"
        if s in {"—", "-", "–"}:
            return "string_dash"
        if PRICE_STRING_RE.fullmatch(s):
            return "string_amount" if parse_price(s) is not None else "string_amount_not_positive"
        if re.fullmatch(r"from\s+\$?\s*[\d,]+(?:\.\d+)?", s, re.IGNORECASE):
            return "string_from"
        if re.fullmatch(r"\$?\s*[\d,]+(?:\.\d+)?\s*[-–—]\s*\$?\s*[\d,]+(?:\.\d+)?", s):
            return "string_range"
        return "string_other"
    return f"other_{type(value).__name__}"


def main_image_url(images: object) -> str | None:
    """The main photo's URL (PHOTO_RULE), or None."""
    if not isinstance(images, list) or not images:
        return None
    entry = next(
        (im for im in images if isinstance(im, dict) and im.get("variant") == "MAIN"), images[0]
    )
    if not isinstance(entry, dict):
        return None
    url = entry.get("large")
    if isinstance(url, str) and url.strip():
        return url.strip()
    return None


def rating_count(value: object) -> tuple[int, bool]:
    """(rating count, anomaly). Missing or null = 0. Anything not a count is 0 and an anomaly."""
    if value is None:
        return 0, False
    if isinstance(value, bool):
        return 0, True
    if isinstance(value, int):
        return (value, False) if value >= 0 else (0, True)
    if isinstance(value, float):
        if math.isfinite(value) and value >= 0 and value.is_integer():
            return int(value), True
        return 0, True
    if isinstance(value, str) and re.fullmatch(r"\d+", value.strip()):
        return int(value.strip()), True
    return 0, True


def product_id(value: object) -> str | None:
    """`parent_asin` if it is a 10-character ASIN (A-Z, 0-9), else None."""
    if isinstance(value, str) and ASIN_RE.fullmatch(value):
        return value
    return None


def has_title(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def asins_from_urls(urls: Iterable[object]) -> tuple[set[str], int]:
    """ASINs from the 2020 `Product Url` values: (unique set, row count). Fails on any row without
    exactly one `/dp/<ASIN>`."""
    found: set[str] = set()
    rows = 0
    for url in urls:
        rows += 1
        hits = DP_ASIN_RE.findall(url) if isinstance(url, str) else []
        if len(hits) != 1:
            raise ValueError(f"2020 row {rows}: expected one /dp/<ASIN> in {url!r}")
        found.add(hits[0])
    return found, rows


_INVERT = str.maketrans({chr(c): chr(255 - c) for c in range(128)})


def _inverted(pid: str) -> str:
    """Reverses string order for fixed-length ASCII IDs, so a min-heap keeps the smallest IDs."""
    return pid.translate(_INVERT)


def rank_key(rating: int, pid: str) -> tuple[int, str]:
    """Sort key for RANK_RULE (ascending sort = best first)."""
    return (-rating, pid)


# --------------------------------------------------------------------------------------------
# Quotas (pure)
# --------------------------------------------------------------------------------------------


def _as_fraction(x: object) -> Fraction:
    if isinstance(x, Fraction):
        return x
    if isinstance(x, float):
        return Fraction(repr(x))
    return Fraction(x)  # int or str such as "0.15"


def _clamp(x: Fraction, lo: int, hi: int) -> Fraction:
    return min(max(x, Fraction(lo)), Fraction(hi))


def _water_fill(
    weights: Mapping[str, int], lower: Mapping[str, int], upper: Mapping[str, int], target: int
) -> dict[str, Fraction]:
    """Exact q_d = clamp(lam * w_d, lower_d, upper_d) with sum q_d == target (all w_d > 0).

    Proportional to weight, with anything a bound cuts off redistributed proportionally among the
    departments still between their bounds. Requires sum(lower) <= target <= sum(upper).
    """
    names = sorted(weights)

    def total_at(lam: Fraction) -> Fraction:
        return sum((_clamp(lam * weights[n], lower[n], upper[n]) for n in names), Fraction(0))

    lam = Fraction(0)
    if total_at(lam) < target:
        points = sorted(
            {Fraction(lower[n], weights[n]) for n in names}
            | {Fraction(upper[n], weights[n]) for n in names}
        )
        prev, f_prev = Fraction(0), total_at(Fraction(0))
        for p in points:
            f_p = total_at(p)
            if f_p >= target:  # total_at is linear on [prev, p]
                lam = prev + (target - f_prev) * (p - prev) / (f_p - f_prev)
                break
            prev, f_prev = p, f_p
        else:  # pragma: no cover - excluded by the precondition
            raise AssertionError("water fill found no solution")
    out = {n: _clamp(lam * weights[n], lower[n], upper[n]) for n in names}
    assert sum(out.values()) == target
    return out


def _largest_remainder(exact: Mapping[str, Fraction], total: int) -> dict[str, int]:
    """Round exact quotas summing to `total` to integers: floors, then +1 by largest remainder,
    ties by department name."""
    assert sum(exact.values()) == total
    base = {n: math.floor(q) for n, q in exact.items()}
    left = total - sum(base.values())
    order = sorted(exact, key=lambda n: (-(exact[n] - base[n]), n))
    for n in order[:left]:
        assert exact[n] > base[n]
        base[n] += 1
    return {n: base[n] for n in sorted(base)}


def allocate(
    weights: Mapping[str, int],
    available: Mapping[str, int],
    total: int = TOTAL,
    cap_share: object = CAP_SHARE,
    floor: int = FLOOR,
) -> dict[str, int]:
    """Department quotas.

    upper_d = min(cap, available_d) with cap = floor(cap_share * total); lower_d = min(floor,
    upper_d). If every department's upper bound together is <= total, each gets its upper bound
    (every allowed product). Otherwise quotas are proportional to weight between those bounds
    (exact water-filling: surplus from capped or exhausted departments goes proportionally to the
    rest; departments under the floor are raised to it), then rounded by largest remainder, ties
    by name, so they sum to exactly `total`. Weight-0 departments get their floor; only if every
    weighted department is at its upper bound do they share the rest equally (between bounds).
    """
    if set(weights) != set(available):
        raise ValueError("weights and available must name the same departments")
    for name in weights:
        for label, v in (("weight", weights[name]), ("available", available[name])):
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise ValueError(f"{label} for {name} must be a non-negative int, got {v!r}")
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        raise ValueError("total must be a non-negative int")
    if isinstance(floor, bool) or not isinstance(floor, int) or floor < 0:
        raise ValueError("floor must be a non-negative int")
    share = _as_fraction(cap_share)
    if not 0 < share <= 1:
        raise ValueError("cap_share must be in (0, 1]")

    names = sorted(weights)
    cap = math.floor(share * total)
    upper = {n: min(cap, available[n]) for n in names}
    lower = {n: min(floor, upper[n]) for n in names}
    if sum(upper.values()) <= total:
        return dict(upper)
    if sum(lower.values()) > total:
        raise ValueError(f"floors need {sum(lower.values())} products, more than total {total}")

    positive = [n for n in names if weights[n] > 0]
    zero = [n for n in names if weights[n] == 0]
    exact: dict[str, Fraction] = {n: Fraction(lower[n]) for n in names}
    zero_floor = sum(lower[n] for n in zero)
    if sum(upper[n] for n in positive) + zero_floor >= total:
        exact.update(
            _water_fill({n: weights[n] for n in positive}, lower, upper, total - zero_floor)
        )
    else:
        for n in positive:
            exact[n] = Fraction(upper[n])
        rest = total - sum(upper[n] for n in positive)
        exact.update(_water_fill({n: 1 for n in zero}, lower, upper, rest))
    return _largest_remainder(exact, total)


# --------------------------------------------------------------------------------------------
# One department: stream, filter, rank (pure apart from `log`)
# --------------------------------------------------------------------------------------------


@dataclass
class DepartmentPass:
    stats: dict
    candidates: list[bytes]  # verbatim lines, best first, at most k
    eligible: list[tuple[str, int]]  # (product ID, rating count) owned here, in file order


def _loads(line: bytes) -> object:
    try:
        return orjson.loads(line)
    except orjson.JSONDecodeError:
        return json.loads(line)  # more lenient (e.g. very large integers); may raise ValueError


def process_department(
    name: str,
    chunks: Iterable[bytes],
    *,
    expected_size: int,
    expected_sha256: str,
    asins_2020: set[str] | frozenset[str],
    owners: Mapping[str, str],
    k: int,
    log: Callable[[str], None] = print,
    clock: Callable[[], float] = time.monotonic,
    progress_every: float = PROGRESS_EVERY_S,
) -> DepartmentPass:
    """Filter and rank one department file streamed as byte chunks.

    `owners` maps product IDs already owned by an earlier department to that department; it is not
    modified. The byte count and sha256 must match the tree's, or this raises.
    """
    digest = hashlib.sha256()
    nbytes = 0
    buf = b""
    rejected: Counter[str] = Counter()
    shapes: Counter[str] = Counter()
    other_prices: Counter[str] = Counter()
    dup_earlier: Counter[str] = Counter()
    c = Counter()  # scalar counters
    bad_json_offsets: list[int] = []
    heap: list[tuple[int, str, bytes]] = []
    own: set[str] = set()
    eligible: list[tuple[str, int]] = []
    line_start = 0  # byte offset of the line being handled

    def handle(line: bytes) -> None:
        if not line.strip():
            c["blank_lines"] += 1
            return
        try:
            d = _loads(line)
        except ValueError:
            d = None
        if not isinstance(d, dict):
            c["bad_json_lines"] += 1
            if len(bad_json_offsets) < 20:
                bad_json_offsets.append(line_start)
            return
        c["items_scanned"] += 1
        price = d.get("price")
        shape = price_shape(price)
        shapes[shape] += 1
        if shape == "string_other":
            example = price[:80]
            if len(other_prices) < 50 or example in other_prices:
                other_prices[example] += 1
        rating, anomaly = rating_count(d.get("rating_number"))
        c["rating_number_anomalies"] += anomaly

        pid = product_id(d.get("parent_asin"))
        url = None
        reason = None
        if pid is None:
            reason = "no_id"
        elif not has_title(d.get("title")):
            reason = "no_title"
        else:
            url = main_image_url(d.get("images"))
            if url is None:
                reason = "no_photo"
            elif parse_price(price) is None:
                reason = "no_price"
                if shape == "string_from" and pid not in asins_2020:
                    c["price_from_otherwise_eligible"] += 1
                    c["price_from_otherwise_eligible_1000_plus"] += rating >= WEIGHT_MIN_RATINGS
            elif pid in asins_2020:
                reason = "in_2020"
        if reason is not None:
            rejected[reason] += 1
            return
        c["eligible_before_dedupe"] += 1
        if pid in own:
            c["duplicates_same_department"] += 1
            return
        owner = owners.get(pid)
        if owner is not None:
            dup_earlier[owner] += 1
            return
        own.add(pid)
        eligible.append((pid, rating))
        c["eligible"] += 1
        c["eligible_1000_plus"] += rating >= WEIGHT_MIN_RATINGS
        c["main_url_not_amazon_cdn"] += not url.startswith("https://m.media-amazon.com/")
        item = (rating, _inverted(pid), line)
        if len(heap) < k:
            heapq.heappush(heap, item)
        elif item[:2] > heap[0][:2]:
            heapq.heapreplace(heap, item)

    started = clock()
    last_report = started
    for chunk in chunks:
        digest.update(chunk)
        nbytes += len(chunk)
        buf += chunk
        parts = buf.split(b"\n")
        buf = parts.pop()
        for part in parts:
            handle(part)
            line_start += len(part) + 1
        now = clock()
        if now - last_report >= progress_every:
            last_report = now
            mb, secs = nbytes / 1e6, max(now - started, 1e-9)
            eta = (expected_size - nbytes) / max(nbytes / secs, 1.0)
            log(
                f"  {name}: {mb:,.1f} / {expected_size / 1e6:,.1f} MB "
                f"({100 * nbytes / max(expected_size, 1):.0f}%), {mb / secs:.1f} MB/s, "
                f"{c['items_scanned']:,} items, {c['eligible']:,} eligible, ETA {eta / 60:.1f} min"
            )
    if buf:
        handle(buf)
    seconds = clock() - started
    if nbytes != expected_size:
        raise RuntimeError(f"{name}: streamed {nbytes} bytes, expected {expected_size}")
    sha = digest.hexdigest()
    if sha != expected_sha256:
        raise RuntimeError(f"{name}: sha256 {sha} does not match the tree's {expected_sha256}")

    candidates = [line for _, _, line in sorted(heap, reverse=True)]
    stats = {
        "department": name,
        "bytes_streamed": nbytes,
        "sha256": sha,
        "sha256_verified": True,
        "seconds": round(seconds, 1),
        "mb_per_s": round(nbytes / 1e6 / max(seconds, 1e-9), 1),
        "items_scanned": c["items_scanned"],
        "blank_lines": c["blank_lines"],
        "bad_json_lines": c["bad_json_lines"],
        "bad_json_offsets": bad_json_offsets,
        "rejected": {r: rejected[r] for r in REJECTION_ORDER},
        "eligible_before_dedupe": c["eligible_before_dedupe"],
        "duplicates_same_department": c["duplicates_same_department"],
        "duplicates_earlier_department": dict(sorted(dup_earlier.items())),
        "eligible": c["eligible"],
        "eligible_1000_plus": c["eligible_1000_plus"],
        "candidates_kept": len(candidates),
        "price_shapes": dict(sorted(shapes.items())),
        "price_other_examples": dict(other_prices.most_common(20)),
        "price_from_otherwise_eligible": c["price_from_otherwise_eligible"],
        "price_from_otherwise_eligible_1000_plus": c["price_from_otherwise_eligible_1000_plus"],
        "rating_number_anomalies": c["rating_number_anomalies"],
        "main_url_not_amazon_cdn": c["main_url_not_amazon_cdn"],
    }
    return DepartmentPass(stats=stats, candidates=candidates, eligible=eligible)


def parse_candidate(line: bytes) -> tuple[str, int, str]:
    """(product ID, rating count, main image URL) of a candidate line; fails if not eligible."""
    d = _loads(line)
    assert isinstance(d, dict)
    pid = product_id(d.get("parent_asin"))
    url = main_image_url(d.get("images"))
    ok = has_title(d.get("title")) and parse_price(d.get("price")) is not None
    if pid is None or url is None or not ok:
        raise RuntimeError(f"candidate line is not eligible: {line[:120]!r}")
    return pid, rating_count(d.get("rating_number"))[0], url


# --------------------------------------------------------------------------------------------
# Network: the tree listing and resumable streams
# --------------------------------------------------------------------------------------------

Opener = Callable[..., object]


@dataclass(frozen=True)
class SourceFile:
    department: str
    path: str
    size: int
    sha256: str


def _retrying(what: str, attempt: Callable[[], object], sleep: Callable[[float], None], log):
    for n in range(HTTP_MAX_CONSECUTIVE_FAILURES + 1):
        try:
            return attempt()
        except (OSError, http.client.HTTPException) as e:
            if n == HTTP_MAX_CONSECUTIVE_FAILURES:
                raise
            wait = HTTP_BACKOFF_S[min(n, len(HTTP_BACKOFF_S) - 1)]
            log(f"  {what}: {type(e).__name__}: {str(e)[:120]}; retry in {wait}s")
            sleep(wait)
    raise AssertionError("unreachable")


def fetch_tree(opener: Opener = urllib.request.urlopen, sleep=time.sleep, log=print) -> list[dict]:
    """The pinned revision's listing of META_DIR (follows `Link: rel="next"` pages)."""
    entries: list[dict] = []
    url: str | None = TREE_URL
    while url:

        def get(u: str = url) -> tuple[list, str | None]:
            req = urllib.request.Request(u, headers={"User-Agent": USER_AGENT})
            with opener(req, timeout=HTTP_TIMEOUT_S) as resp:
                return json.loads(resp.read()), resp.headers.get("Link")

        page, link = _retrying("tree listing", get, sleep, log)
        entries.extend(page)
        m = re.search(r'<([^>]+)>;\s*rel="next"', link or "")
        url = m.group(1) if m else None
    return entries


def check_tree(
    entries: Iterable[Mapping],
    included: Iterable[str] = INCLUDED_DEPARTMENTS,
    excluded: Iterable[str] = EXCLUDED_DEPARTMENTS,
) -> dict[str, SourceFile]:
    """Validate the listing against the pinned department lists; return the included files.

    Fails on any entry that is not a `meta_<Department>.jsonl` file of a known department, on a
    known department missing from the tree, and on a file without a sha256 and size."""
    included, excluded = set(included), set(excluded)
    seen: dict[str, SourceFile] = {}
    for e in entries:
        path = e.get("path", "")
        m = re.fullmatch(re.escape(META_DIR) + r"/meta_(.+)\.jsonl", path)
        if e.get("type") != "file" or not m:
            raise RuntimeError(f"unexpected entry in the tree: {e.get('type')} {path!r}")
        dept = m.group(1)
        if dept not in included and dept not in excluded:
            raise RuntimeError(f"department {dept!r} is in neither the included nor excluded list")
        lfs = e.get("lfs") or {}
        sha, size = lfs.get("oid"), e.get("size")
        if not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)):
            raise RuntimeError(f"{path}: no sha256 in the tree listing")
        if not isinstance(size, int) or lfs.get("size") != size:
            raise RuntimeError(f"{path}: size missing or inconsistent in the tree listing")
        seen[dept] = SourceFile(dept, path, size, sha)
    missing = (included | excluded) - set(seen)
    if missing:
        raise RuntimeError(f"departments missing from the tree: {sorted(missing)}")
    return {d: seen[d] for d in sorted(included)}


def stream_chunks(
    url: str,
    size: int,
    *,
    opener: Opener = urllib.request.urlopen,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = print,
    chunk_bytes: int = HTTP_CHUNK_BYTES,
) -> Iterator[bytes]:
    """Yield the file's bytes in order, exactly `size` of them.

    Every request asks for `Range: bytes=<offset>-` and must get a 206 whose Content-Range starts
    at that offset (a 200 is accepted only at offset 0). A dropped connection, timeout or server
    error resumes at the offset reached; HTTP_MAX_CONSECUTIVE_FAILURES failures in a row without a
    byte of progress raise.
    """
    offset = 0
    failures = 0
    while offset < size:
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept-Encoding": "identity",
                    "Range": f"bytes={offset}-",
                },
            )
            with opener(req, timeout=HTTP_TIMEOUT_S) as resp:
                status = getattr(resp, "status", None)
                if status == 206:
                    cr = resp.headers.get("Content-Range", "")
                    m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+|\*)", cr.strip())
                    if not m or int(m.group(1)) != offset:
                        raise http.client.HTTPException(f"bad Content-Range {cr!r} at {offset}")
                    if m.group(3) != "*" and int(m.group(3)) != size:
                        raise RuntimeError(f"server reports {m.group(3)} bytes, expected {size}")
                elif not (status == 200 and offset == 0):
                    raise http.client.HTTPException(f"HTTP {status} for a range at {offset}")
                while offset < size:
                    chunk = resp.read(min(chunk_bytes, size - offset))
                    if not chunk:
                        break
                    offset += len(chunk)
                    failures = 0
                    yield chunk
                if offset < size:
                    raise http.client.IncompleteRead(b"", size - offset)
        except urllib.error.HTTPError as e:
            # 404/410: the pinned file is gone, retrying won't help. Anything else (403 from an
            # expired signed CDN URL, 429, 5xx) retries: each attempt re-resolves the URL.
            if e.code in (404, 410):
                raise
            failures += 1
            if failures > HTTP_MAX_CONSECUTIVE_FAILURES:
                raise
            wait = HTTP_BACKOFF_S[min(failures - 1, len(HTTP_BACKOFF_S) - 1)]
            log(f"  stream: HTTP {e.code} at byte {offset:,}; retry in {wait}s")
            sleep(wait)
        except (OSError, http.client.HTTPException) as e:
            failures += 1
            if failures > HTTP_MAX_CONSECUTIVE_FAILURES:
                raise
            wait = HTTP_BACKOFF_S[min(failures - 1, len(HTTP_BACKOFF_S) - 1)]
            err = f"{type(e).__name__}: {str(e)[:120]}"
            log(f"  stream: {err} at byte {offset:,}; retry in {wait}s (resuming with Range)")
            sleep(wait)


# --------------------------------------------------------------------------------------------
# 2020 project catalog
# --------------------------------------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_2020_asins(path: Path) -> set[str]:
    """The 2020 catalog's ASINs; the file's hash, row count and unique count must match the pins."""
    if not path.exists():
        raise FileNotFoundError(f"2020 catalog not found: {path}")
    sha = _sha256_file(path)
    if sha != PROJECT_2020_SHA256:
        raise RuntimeError(f"2020 catalog sha256 {sha} does not match the pinned hash")
    import pyarrow.parquet as pq  # only needed here

    urls = pq.read_table(path, columns=[PROJECT_2020_URL_COLUMN]).column(0).to_pylist()
    asins, rows = asins_from_urls(urls)
    if rows != PROJECT_2020_ROWS or len(asins) != PROJECT_2020_UNIQUE_ASINS:
        raise RuntimeError(f"2020 catalog: {rows} rows, {len(asins)} ASINs; not the pinned counts")
    return asins


def set_digest(ids: Iterable[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


# --------------------------------------------------------------------------------------------
# Checkpoints and outputs
# --------------------------------------------------------------------------------------------


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _gzip_lines(lines: Iterable[bytes], level: int = 6) -> tuple[bytes, str, int]:
    """(gzip bytes with a fixed header, sha256 of the uncompressed content, line count)."""
    out = io.BytesIO()
    raw_hash = hashlib.sha256()
    n = 0
    with gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=0, compresslevel=level) as gz:
        for line in lines:
            gz.write(line)
            gz.write(b"\n")
            raw_hash.update(line)
            raw_hash.update(b"\n")
            n += 1
    return out.getvalue(), raw_hash.hexdigest(), n


def _read_gz_lines(path: Path) -> Iterator[bytes]:
    with gzip.open(path, "rb") as f:
        for line in f:
            yield line[:-1] if line.endswith(b"\n") else line


class Checkpoints:
    """Per-department files in the work dir; `<dept>.done` is written last and names the rest."""

    def __init__(self, work_dir: Path):
        self.dir = work_dir

    def paths(self, dept: str) -> dict[str, Path]:
        return {
            "candidates": self.dir / f"{dept}.candidates.jsonl.gz",
            "eligible": self.dir / f"{dept}.eligible.tsv.gz",
            "stats": self.dir / f"{dept}.stats.json",
            "done": self.dir / f"{dept}.done.json",
        }

    def clear(self, dept: str) -> None:
        for p in self.paths(dept).values():
            for q in (p, p.with_name(p.name + ".tmp")):
                q.unlink(missing_ok=True)

    def save(self, dept: str, result: DepartmentPass, fingerprint: dict) -> dict:
        p = self.paths(dept)
        cand, _, _ = _gzip_lines(result.candidates)
        elig, _, _ = _gzip_lines(f"{pid}\t{r}".encode() for pid, r in result.eligible)
        stats = orjson.dumps(result.stats, option=orjson.OPT_INDENT_2) + b"\n"
        _atomic_write(p["candidates"], cand)
        _atomic_write(p["eligible"], elig)
        _atomic_write(p["stats"], stats)
        done = {
            "fingerprint": fingerprint,
            "files": {
                "candidates": hashlib.sha256(cand).hexdigest(),
                "eligible": hashlib.sha256(elig).hexdigest(),
                "stats": hashlib.sha256(stats).hexdigest(),
            },
        }
        _atomic_write(p["done"], orjson.dumps(done, option=orjson.OPT_INDENT_2) + b"\n")
        return done

    def load_done(self, dept: str) -> dict | None:
        p = self.paths(dept)["done"]
        return json.loads(p.read_text()) if p.exists() else None

    def verify_files(self, dept: str, done: dict) -> None:
        p = self.paths(dept)
        for key, sha in done["files"].items():
            if not p[key].exists() or _sha256_file(p[key]) != sha:
                raise RuntimeError(
                    f"checkpoint {p[key].name} is missing or changed; delete {p['done'].name} "
                    f"to redo {dept}"
                )

    def load_stats(self, dept: str) -> dict:
        return json.loads(self.paths(dept)["stats"].read_text())

    def load_eligible(self, dept: str) -> Iterator[tuple[str, int]]:
        for line in _read_gz_lines(self.paths(dept)["eligible"]):
            pid, r = line.decode().split("\t")
            yield pid, int(r)

    def load_candidates(self, dept: str) -> Iterator[bytes]:
        return _read_gz_lines(self.paths(dept)["candidates"])


@dataclass
class Config:
    departments: list[str]
    total: int
    cap_share: Fraction
    floor: int
    k: int
    work_dir: Path
    manifest_path: Path
    summary_path: Path
    raw_path: Path
    project_2020: Path
    dry_run: bool
    overwrite: bool = False

    @property
    def cap(self) -> int:
        return math.floor(self.cap_share * self.total)


def _display_path(path: Path) -> str:
    """Repo-relative when inside the repo (the summary is committed: no absolute paths)."""
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.name


def run_selection(
    cfg: Config,
    files: Mapping[str, SourceFile],
    asins_2020: set[str],
    open_stream: Callable[[SourceFile], Iterable[bytes]],
    log: Callable[[str], None] = print,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Stream (or resume) each department in order, allocate, and write the three outputs."""
    if cfg.k < cfg.cap:
        raise ValueError(f"candidates per department ({cfg.k}) must be >= the cap ({cfg.cap})")
    depts = sorted(cfg.departments)
    unknown = [d for d in depts if d not in files]
    if unknown:
        raise ValueError(f"not included departments: {unknown}")
    # The summary is written last, so it marks a finished selection. A manifest or raw file without
    # it is left from a run that died while writing and is simply replaced.
    if not cfg.overwrite and cfg.summary_path.exists():
        raise FileExistsError(
            f"{cfg.summary_path} exists: the selection already finished and the list is locked; "
            "pass --overwrite only if a new decision-log entry says to redo it"
        )
    cfg.work_dir.mkdir(parents=True, exist_ok=True)
    ck = Checkpoints(cfg.work_dir)
    asins_digest = set_digest(asins_2020)
    total_bytes = sum(files[d].size for d in depts)
    log(f"{len(depts)} departments, {total_bytes / 1e9:,.2f} GB to stream; work dir {cfg.work_dir}")

    owners: dict[str, str] = {}
    prior: list[list[str]] = []  # [[department, eligible-file sha256], ...] in order
    all_stats: dict[str, dict] = {}
    bytes_done = 0
    for i, dept in enumerate(depts, 1):
        f = files[dept]
        fingerprint = {
            "rules_version": RULES_VERSION,
            "revision": REVISION,
            "file": f.path,
            "file_size": f.size,
            "file_sha256": f.sha256,
            "candidates_per_department": cfg.k,
            "asins_2020_sha256": asins_digest,
            "prior_departments": [list(x) for x in prior],
        }
        done = ck.load_done(dept)
        if done is not None:
            if done["fingerprint"] != fingerprint:
                raise RuntimeError(
                    f"{dept}: the checkpoint in {cfg.work_dir} was made with other settings or "
                    "another department list; use a fresh work dir (or delete it)"
                )
            ck.verify_files(dept, done)
            stats = ck.load_stats(dept)
            n = n1000 = 0
            for pid, r in ck.load_eligible(dept):
                if pid in owners:
                    raise RuntimeError(f"{dept}: checkpoint repeats {pid} owned by {owners[pid]}")
                owners[pid] = dept
                n += 1
                n1000 += r >= WEIGHT_MIN_RATINGS
            if (n, n1000) != (stats["eligible"], stats["eligible_1000_plus"]):
                raise RuntimeError(f"{dept}: checkpoint counts disagree with its stats")
            log(f"[{i}/{len(depts)}] {dept}: done earlier, skipped ({n:,} eligible)")
        else:
            ck.clear(dept)
            log(f"[{i}/{len(depts)}] {dept}: streaming {f.size / 1e6:,.1f} MB")
            result = process_department(
                dept,
                open_stream(f),
                expected_size=f.size,
                expected_sha256=f.sha256,
                asins_2020=asins_2020,
                owners=owners,
                k=cfg.k,
                log=log,
            )
            done = ck.save(dept, result, fingerprint)
            stats = result.stats
            for pid, _ in result.eligible:
                owners[pid] = dept
            dups = sum(stats["duplicates_earlier_department"].values())
            log(
                f"  {dept} done: {stats['items_scanned']:,} items in {stats['seconds']:,.0f}s "
                f"({stats['mb_per_s']} MB/s); eligible {stats['eligible']:,} "
                f"(1,000+: {stats['eligible_1000_plus']:,}); duplicates of earlier "
                f"departments {dups:,}, within the file {stats['duplicates_same_department']:,}"
            )
        prior.append([dept, done["files"]["eligible"]])
        all_stats[dept] = stats
        bytes_done += f.size
        log(
            f"  overall: {bytes_done / 1e9:,.2f} / {total_bytes / 1e9:,.2f} GB "
            f"({100 * bytes_done / max(total_bytes, 1):.0f}%), {len(owners):,} eligible so far"
        )

    weights = {d: all_stats[d]["eligible_1000_plus"] for d in depts}
    available = {d: all_stats[d]["eligible"] for d in depts}
    quotas = allocate(weights, available, cfg.total, cfg.cap_share, cfg.floor)
    want = min(cfg.total, sum(available.values()))
    if sum(quotas.values()) != want:
        msg = f"quotas sum to {sum(quotas.values()):,}, not {want:,} (the cap binds)"
        if not cfg.dry_run:
            raise RuntimeError(msg)
        log("WARNING (dry run): " + msg)

    # Assemble: department order, then rank.
    rows: list[tuple[str, str, int, str]] = []
    raw_lines: list[bytes] = []
    taken: dict[str, int] = {}
    selected_ids: set[str] = set()
    for dept in depts:
        q = quotas[dept]
        got = 0
        prev_key = None
        for line in ck.load_candidates(dept):
            if got == q:
                break
            pid, rating, url = parse_candidate(line)
            key = rank_key(rating, pid)
            if prev_key is not None and not key > prev_key:
                raise RuntimeError(f"{dept}: candidates out of rank order at {pid}")
            if pid in selected_ids or pid in asins_2020 or owners.get(pid) != dept:
                raise RuntimeError(
                    f"{dept}: {pid} is a duplicate, a 2020 product or not owned here"
                )
            prev_key = key
            selected_ids.add(pid)
            rows.append((pid, dept, rating, url))
            raw_lines.append(line)
            got += 1
        if got != q:
            raise RuntimeError(f"{dept}: quota {q} but only {got} candidates (raise k)")
        taken[dept] = got

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf, lineterminator="\n")
    writer.writerow(MANIFEST_HEADER)
    writer.writerows(rows)
    manifest_bytes = csv_buf.getvalue().encode("utf-8")
    raw_gz, raw_sha_uncompressed, raw_n = _gzip_lines(raw_lines, level=RAW_GZIP_LEVEL)
    assert raw_n == len(rows)

    per_dept = {}
    for d in depts:
        s = all_stats[d]
        per_dept[d] = {
            "file": files[d].path,
            "bytes_streamed": s["bytes_streamed"],
            "sha256": s["sha256"],
            "sha256_verified": s["sha256_verified"],
            "items_scanned": s["items_scanned"],
            "eligible": s["eligible"],
            "eligible_1000_plus": s["eligible_1000_plus"],
            "quota": quotas[d],
            "taken": taken[d],
            "rating_number_of_last_taken": rows_last_rating(rows, d),
            "eligible_before_dedupe": s["eligible_before_dedupe"],
            "duplicates_earlier_department": s["duplicates_earlier_department"],
            "duplicates_same_department": s["duplicates_same_department"],
            "rejected": s["rejected"],
            "price_shapes": s["price_shapes"],
            "price_other_examples": s["price_other_examples"],
            "price_from_otherwise_eligible": s["price_from_otherwise_eligible"],
            "price_from_otherwise_eligible_1000_plus": s["price_from_otherwise_eligible_1000_plus"],
            "blank_lines": s["blank_lines"],
            "bad_json_lines": s["bad_json_lines"],
            "rating_number_anomalies": s["rating_number_anomalies"],
            "main_url_not_amazon_cdn": s["main_url_not_amazon_cdn"],
            "stream_seconds": s["seconds"],
            "stream_mb_per_s": s["mb_per_s"],
        }
    pairs = [
        {"kept_in": kept, "dropped_from": d, "count": n}
        for d in depts
        for kept, n in all_stats[d]["duplicates_earlier_department"].items()
    ]

    def tot(key: str) -> int:
        return sum(per_dept[d][key] for d in depts)

    summary = {
        "rules_version": RULES_VERSION,
        "dataset": DATASET,
        "revision": REVISION,
        "source_dir": META_DIR,
        "run_date_utc": now().isoformat(timespec="seconds"),
        "dry_run": cfg.dry_run,
        "constants": {
            "total": cfg.total,
            "cap_share": str(cfg.cap_share),
            "cap": cfg.cap,
            "floor": cfg.floor,
            "weight_min_ratings": WEIGHT_MIN_RATINGS,
            "candidates_per_department": cfg.k,
        },
        "rules": {
            "price": PRICE_RULE,
            "main_photo": PHOTO_RULE,
            "rank": RANK_RULE,
            "duplicates": DEDUPE_RULE,
            "rejection_order": list(REJECTION_ORDER),
        },
        "project_2020": {
            "path": PROJECT_2020_RELPATH,
            "sha256": PROJECT_2020_SHA256,
            "unique_asins": len(asins_2020),
        },
        "departments_included": list(INCLUDED_DEPARTMENTS),
        "departments_excluded": list(EXCLUDED_DEPARTMENTS),
        "departments_run": depts,
        "departments": per_dept,
        "duplicates": {
            "earlier_department": sum(p["count"] for p in pairs),
            "same_department": tot("duplicates_same_department"),
            "pairs": pairs,
        },
        "totals": {
            "bytes_streamed": tot("bytes_streamed"),
            "items_scanned": tot("items_scanned"),
            "eligible": tot("eligible"),
            "eligible_1000_plus": tot("eligible_1000_plus"),
            "quota": tot("quota"),
            "taken": tot("taken"),
        },
        "outputs": {
            "manifest": {
                "path": _display_path(cfg.manifest_path),
                "rows": len(rows),
                "sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            },
            "raw_records": {
                "path": _display_path(cfg.raw_path),
                "lines": raw_n,
                "sha256": hashlib.sha256(raw_gz).hexdigest(),
                "sha256_uncompressed": raw_sha_uncompressed,
                "gzip": f"level {RAW_GZIP_LEVEL}, mtime 0, no file name",
            },
        },
    }
    _atomic_write(cfg.raw_path, raw_gz)
    _atomic_write(cfg.manifest_path, manifest_bytes)
    _atomic_write(
        cfg.summary_path, (json.dumps(summary, indent=2, ensure_ascii=False) + "\n").encode()
    )
    log(f"Wrote {len(rows):,} products: {cfg.manifest_path}, {cfg.raw_path}, {cfg.summary_path}")
    for d in depts:
        p = per_dept[d]
        log(
            f"  {d:30s} eligible {p['eligible']:>9,}  1,000+ {p['eligible_1000_plus']:>7,}  "
            f"quota {p['quota']:>6,}  taken {p['taken']:>6,}"
        )
    return summary


def rows_last_rating(rows: list[tuple[str, str, int, str]], dept: str) -> int | None:
    last = None
    for _, d, r, _ in rows:
        if d == dept:
            last = r
    return last


# --------------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------------


def parse_config(argv: list[str] | None = None) -> Config:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--departments", help="comma-separated included departments (dry run)")
    ap.add_argument("--total", type=int, help=f"products to select (dry run; real: {TOTAL})")
    ap.add_argument("--cap-share", help="cap per department as a share of the total (dry run)")
    ap.add_argument("--floor", type=int, help=f"floor per department (dry run; real: {FLOOR})")
    ap.add_argument("--work-dir", type=Path, help="checkpoint dir (required for a dry run)")
    ap.add_argument("--out-dir", type=Path, help="dir for all three outputs (required, dry run)")
    ap.add_argument("--overwrite", action="store_true", help="replace existing real outputs")
    a = ap.parse_args(argv)

    overrides = any(x is not None for x in (a.departments, a.total, a.cap_share, a.floor))
    scratch = a.work_dir is not None or a.out_dir is not None
    dry = overrides or scratch
    if dry:
        if a.work_dir is None or a.out_dir is None:
            ap.error("a dry run (any override, --work-dir or --out-dir) needs both dirs")
        work, out = a.work_dir.resolve(), a.out_dir.resolve()
        protected = {
            DEFAULT_WORK_DIR.resolve(),
            DEFAULT_MANIFEST_DIR.resolve(),
            DEFAULT_RAW_DIR.resolve(),
        }
        if work in protected or out in protected:
            ap.error("a dry run may not use the real work or output directories")
        manifest, summary, raw = out / MANIFEST_NAME, out / SUMMARY_NAME, out / RAW_NAME
    else:
        work = DEFAULT_WORK_DIR
        manifest = DEFAULT_MANIFEST_DIR / MANIFEST_NAME
        summary = DEFAULT_MANIFEST_DIR / SUMMARY_NAME
        raw = DEFAULT_RAW_DIR / RAW_NAME

    if a.departments:
        depts = sorted({d.strip() for d in a.departments.split(",") if d.strip()})
        bad = [d for d in depts if d not in INCLUDED_DEPARTMENTS]
        if bad:
            ap.error(f"not included departments: {bad}")
    else:
        depts = list(INCLUDED_DEPARTMENTS)
    try:
        share = Fraction(a.cap_share) if a.cap_share is not None else CAP_SHARE
    except ValueError:
        ap.error(f"--cap-share must be a number, got {a.cap_share!r}")
    if not 0 < share <= 1:
        ap.error("--cap-share must be in (0, 1]")
    cfg = Config(
        departments=depts,
        total=a.total if a.total is not None else TOTAL,
        cap_share=share,
        floor=a.floor if a.floor is not None else FLOOR,
        k=CANDIDATES_PER_DEPARTMENT,
        work_dir=work,
        manifest_path=manifest,
        summary_path=summary,
        raw_path=raw,
        project_2020=REPO_ROOT / PROJECT_2020_RELPATH,
        dry_run=dry,
        overwrite=a.overwrite or dry,
    )
    if cfg.total <= 0 or cfg.floor < 0:
        ap.error("--total must be positive and --floor non-negative")
    if cfg.k < cfg.cap:
        ap.error(f"the cap ({cfg.cap}) exceeds the candidates kept per department ({cfg.k})")
    return cfg


def _log(msg: str) -> None:
    print(msg, flush=True)


def main(argv: list[str] | None = None) -> int:
    cfg = parse_config(argv)
    _log(
        f"select_extended_2023 {RULES_VERSION} | revision {REVISION[:12]} | "
        f"{'DRY RUN' if cfg.dry_run else 'REAL RUN'} | total {cfg.total:,}, cap {cfg.cap:,}, "
        f"floor {cfg.floor:,}"
    )
    files = check_tree(fetch_tree(log=_log))
    asins_2020 = load_2020_asins(cfg.project_2020)
    _log(f"2020 catalog: {len(asins_2020):,} ASINs excluded")

    def open_stream(f: SourceFile) -> Iterator[bytes]:
        return stream_chunks(RESOLVE_URL.format(file=f.path.rsplit("/", 1)[1]), f.size, log=_log)

    started = time.monotonic()
    run_selection(cfg, files, asins_2020, open_stream, log=_log)
    _log(f"Finished in {(time.monotonic() - started) / 60:.1f} min")
    return 0


if __name__ == "__main__":
    sys.exit(main())
