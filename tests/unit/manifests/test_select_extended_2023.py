"""Tests for manifests/select_extended_2023.py (no network; the module is loaded from its path)."""

import csv
import gzip
import hashlib
import importlib.util
import io
import json
import random
import re
import sys
import urllib.error
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "manifests" / "select_extended_2023.py"


def _load():
    spec = importlib.util.spec_from_file_location("select_extended_2023", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


m = _load()


def pid(n: int) -> str:
    return f"B{n:09d}"


def img(name: str, variant: str = "MAIN", large: object = "default") -> dict:
    url = f"https://m.media-amazon.com/images/I/{name}.jpg" if large == "default" else large
    return {"thumb": "t", "large": url, "variant": variant, "hi_res": None}


def item(asin: object, *, title="A thing", price=9.99, rating=10, images=None, **extra) -> bytes:
    d = {
        "main_category": "X",
        "title": title,
        "average_rating": 4.5,
        "rating_number": rating,
        "price": price,
        "images": [img(str(asin))] if images is None else images,
        "parent_asin": asin,
    }
    d.update(extra)
    return json.dumps(d).encode()


def jsonl(lines: list[bytes]) -> bytes:
    return b"".join(line + b"\n" for line in lines)


def chunked(data: bytes, size: int):
    for i in range(0, len(data), size):
        yield data[i : i + size]


def run_dept(data: bytes, *, asins_2020=frozenset(), owners=None, k=100, chunk=7, **kw):
    return m.process_department(
        "Dept",
        chunked(data, chunk),
        expected_size=kw.pop("expected_size", len(data)),
        expected_sha256=kw.pop("expected_sha256", hashlib.sha256(data).hexdigest()),
        asins_2020=asins_2020,
        owners=owners or {},
        k=k,
        log=lambda _msg: None,
    )


# --- pinned lists ------------------------------------------------------------------------------


def test_department_lists_are_pinned_and_disjoint():
    assert len(m.INCLUDED_DEPARTMENTS) == 23
    assert len(m.EXCLUDED_DEPARTMENTS) == 11
    assert not set(m.INCLUDED_DEPARTMENTS) & set(m.EXCLUDED_DEPARTMENTS)
    assert set(m.EXCLUDED_DEPARTMENTS) == {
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
    }
    assert m.TOTAL == 75_000 and m.FLOOR == 500 and m.CAP_SHARE == Fraction(3, 20)
    assert m.CANDIDATES_PER_DEPARTMENT >= m.CAP_SHARE * m.TOTAL == 11_250
    assert m.REVISION == "2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e"


# --- price -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [
        (9.99, 9.99),
        (12, 12.0),
        (0.01, 0.01),
        ("12.99", 12.99),
        (" 12.99 ", 12.99),
        ("$5", 5.0),
        ("1,299.00", 1299.0),
        ("$1,299", 1299.0),
        (0, None),
        (0.0, None),
        (-3.5, None),
        (None, None),
        ("None", None),
        ("", None),
        ("—", None),
        ("from 24.24", None),
        ("12.99 - 15.99", None),
        ("0.00", None),
        ("12,99", None),
        ("abc", None),
        (True, None),
        (float("nan"), None),
        (float("inf"), None),
        ([9.99], None),
    ],
)
def test_parse_price(value, expected):
    assert m.parse_price(value) == expected


@pytest.mark.parametrize(
    "value, shape",
    [
        (None, "null"),
        (9.99, "number_positive"),
        (0.0, "number_not_positive"),
        ("9.99", "string_amount"),
        ("0", "string_amount_not_positive"),
        ("—", "string_dash"),
        ("None", "string_None"),
        ("", "string_empty"),
        ("from 24.24", "string_from"),
        ("12.99 - 15.99", "string_range"),
        ("call us", "string_other"),
        (True, "boolean"),
        ({"a": 1}, "other_dict"),
    ],
)
def test_price_shape(value, shape):
    assert m.price_shape(value) == shape


# --- photo, rating, id, title ------------------------------------------------------------------


def test_main_photo_prefers_main_variant_anywhere():
    images = [img("a", "PT01"), img("b", "MAIN"), img("c", "MAIN")]
    assert m.main_image_url(images) == "https://m.media-amazon.com/images/I/b.jpg"


def test_main_photo_falls_back_to_first_entry():
    images = [img("a", "PT01"), img("b", "PT02")]
    assert m.main_image_url(images) == "https://m.media-amazon.com/images/I/a.jpg"


@pytest.mark.parametrize(
    "images",
    [
        [],
        None,
        "not a list",
        [img("a", "MAIN", large=""), img("b", "PT01")],  # the chosen entry decides
        [img("a", "MAIN", large=None)],
        [img("a", "MAIN", large="   ")],
        [{"thumb": "t", "variant": "MAIN"}],
        ["just a string"],
    ],
)
def test_no_usable_photo(images):
    assert m.main_image_url(images) is None


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, (0, False)),
        (0, (0, False)),
        (1234, (1234, False)),
        (12.0, (12, True)),
        ("77", (77, True)),
        (True, (0, True)),
        (-1, (0, True)),
        (1.5, (0, True)),
        ("lots", (0, True)),
    ],
)
def test_rating_count(value, expected):
    assert m.rating_count(value) == expected


@pytest.mark.parametrize(
    "value, ok",
    [("B07KMVJJK7", True), ("0123456789", True), ("b07kmvjjk7", False), ("B07KMVJJK", False)],
)
def test_product_id(value, ok):
    assert (m.product_id(value) == value) is ok
    assert m.product_id(None) is None and m.product_id(123) is None


def test_title():
    assert m.has_title("x") and not m.has_title("") and not m.has_title("  ")
    assert not m.has_title(None) and not m.has_title(["x"])


def test_asins_from_urls():
    urls = [
        "https://www.amazon.com/A-Thing/dp/B07KMVJJK7",
        "https://www.amazon.com/Other/dp/B008AK6DAS",
        "https://www.amazon.com/Dup/dp/B07KMVJJK7",
    ]
    assert m.asins_from_urls(urls) == ({"B07KMVJJK7", "B008AK6DAS"}, 3)
    with pytest.raises(ValueError):
        m.asins_from_urls(["https://www.amazon.com/no-asin"])
    with pytest.raises(ValueError):
        m.asins_from_urls([None])


def test_load_2020_checks_the_pinned_hash(tmp_path):
    fake = tmp_path / "0000.parquet"
    fake.write_bytes(b"not the pinned file")
    with pytest.raises(RuntimeError, match="sha256"):
        m.load_2020_asins(fake)
    with pytest.raises(FileNotFoundError):
        m.load_2020_asins(tmp_path / "missing.parquet")


# --- allocate ----------------------------------------------------------------------------------


def _real_scale():
    rng = random.Random(7)
    names = sorted(m.INCLUDED_DEPARTMENTS)
    weights = {n: rng.randint(50, 60_000) for n in names}
    available = {n: rng.randint(5_000, 900_000) for n in names}
    return weights, available


def test_allocate_real_scale_sums_exactly_and_respects_bounds():
    weights, available = _real_scale()
    q = m.allocate(weights, available)
    assert sum(q.values()) == 75_000
    for n, v in q.items():
        assert min(500, available[n]) <= v <= min(11_250, available[n])


def test_allocate_is_proportional_between_bounds():
    weights = {"A": 1000, "B": 3000, "C": 6000}
    available = {n: 10**6 for n in weights}
    q = m.allocate(weights, available, total=10_000, cap_share=1, floor=0)
    assert q == {"A": 1000, "B": 3000, "C": 6000}


def test_allocate_few_departments_all_capped():
    # 15% x 3 departments < 100%: every department stops at the cap (1,500), total not reached.
    weights = {"A": 900, "B": 50, "C": 100}
    available = {n: 10**6 for n in weights}
    q = m.allocate(weights, available, total=10_000, cap_share=Fraction(3, 20), floor=0)
    assert q == {"A": 1500, "B": 1500, "C": 1500}


def test_allocate_cap_then_proportional_rest():
    weights = {"A": 900, "B": 10, "C": 20, "D": 30, "E": 40}
    available = {n: 10**6 for n in weights}
    q = m.allocate(weights, available, total=1000, cap_share=Fraction(1, 2), floor=0)
    assert q["A"] == 500
    # The other 500 split 10:20:30:40.
    assert [q[n] for n in "BCDE"] == [50, 100, 150, 200]
    assert sum(q.values()) == 1000


def test_allocate_floor_raises_small_departments():
    weights = {"A": 1, "B": 1000, "C": 1000}
    available = {n: 10**6 for n in weights}
    q = m.allocate(weights, available, total=3000, cap_share=1, floor=500)
    assert q["A"] == 500
    assert q["B"] == q["C"] == 1250


def test_allocate_floor_is_limited_by_available():
    weights = {"A": 1, "B": 1000}
    q = m.allocate(weights, {"A": 120, "B": 10**6}, total=3000, cap_share=1, floor=500)
    assert q == {"A": 120, "B": 2880}


def test_allocate_exhaustion_redistributes():
    weights = {"A": 500, "B": 250, "C": 250}
    available = {"A": 100, "B": 10**6, "C": 10**6}
    q = m.allocate(weights, available, total=1000, cap_share=1, floor=0)
    assert q == {"A": 100, "B": 450, "C": 450}


def test_allocate_weight_zero_gets_the_floor():
    weights = {"A": 0, "B": 100, "C": 300}
    available = {n: 10**6 for n in weights}
    q = m.allocate(weights, available, total=4500, cap_share=1, floor=500)
    assert q == {"A": 500, "B": 1000, "C": 3000}


def test_allocate_weight_zero_absorbs_what_weighted_departments_cannot():
    weights = {"A": 0, "B": 0, "C": 10}
    available = {"A": 10**6, "B": 10**6, "C": 300}
    q = m.allocate(weights, available, total=1001, cap_share=1, floor=100)
    assert q["C"] == 300
    assert q["A"] + q["B"] == 701 and abs(q["A"] - q["B"]) == 1
    assert q["A"] == 351  # the tie goes to the alphabetically first name


def test_allocate_all_weights_zero():
    q = m.allocate({"A": 0, "B": 0}, {"A": 10**6, "B": 10**6}, total=1000, cap_share=1, floor=0)
    assert q == {"A": 500, "B": 500}


def test_allocate_fewer_eligible_than_total_returns_everything():
    q = m.allocate({"A": 5, "B": 0}, {"A": 300, "B": 40}, total=75_000)
    assert q == {"A": 300, "B": 40}


def test_allocate_cap_binding_returns_every_capped_department():
    q = m.allocate({"A": 5, "B": 9}, {"A": 10**6, "B": 10**6}, total=2000)  # cap 300 < floor
    assert q == {"A": 300, "B": 300}


def test_allocate_largest_remainder_ties_by_name():
    q = m.allocate(
        {"B": 1, "A": 1, "C": 1}, {n: 100 for n in "ABC"}, total=10, cap_share=1, floor=0
    )
    assert q == {"A": 4, "B": 3, "C": 3}
    q = m.allocate(
        {"B": 1, "A": 1, "C": 1}, {n: 100 for n in "ABC"}, total=11, cap_share=1, floor=0
    )
    assert q == {"A": 4, "B": 4, "C": 3}


def test_allocate_is_deterministic_and_order_free():
    weights, available = _real_scale()
    first = m.allocate(weights, available)
    shuffled = list(weights)
    random.Random(1).shuffle(shuffled)
    again = m.allocate({n: weights[n] for n in shuffled}, {n: available[n] for n in shuffled})
    assert first == again == m.allocate(weights, available)
    assert list(first) == sorted(first)


def test_allocate_accepts_float_cap_share_exactly():
    weights = {"A": 10**6, **{f"Z{i}": 1 for i in range(10)}}
    available = {n: 10**6 for n in weights}
    q = m.allocate(weights, available, total=75_000, cap_share=0.15, floor=500)
    assert q["A"] == 11_250


def test_allocate_floors_exceeding_total_raise():
    with pytest.raises(ValueError, match="floors"):
        m.allocate({"A": 1, "B": 1, "C": 1}, {n: 10**6 for n in "ABC"}, total=1000, cap_share=1)


@pytest.mark.parametrize(
    "weights, available, kwargs",
    [
        ({"A": 1}, {"B": 1}, {}),
        ({"A": -1}, {"A": 1}, {}),
        ({"A": 1.5}, {"A": 1}, {}),
        ({"A": 1}, {"A": True}, {}),
        ({"A": 1}, {"A": 1}, {"cap_share": 0}),
        ({"A": 1}, {"A": 1}, {"cap_share": 1.5}),
        ({"A": 1}, {"A": 1}, {"total": -1}),
        ({"A": 1}, {"A": 1}, {"floor": -1}),
    ],
)
def test_allocate_rejects_bad_input(weights, available, kwargs):
    with pytest.raises(ValueError):
        m.allocate(weights, available, **kwargs)


def test_allocate_property_random():
    rng = random.Random(11)
    for _ in range(300):
        names = [f"D{i:02d}" for i in range(rng.randint(1, 12))]
        weights = {n: rng.choice([0, rng.randint(1, 5000)]) for n in names}
        available = {n: rng.randint(0, 3000) for n in names}
        total = rng.randint(1, 20_000)
        share = Fraction(rng.randint(1, 20), 20)
        floor = rng.randint(0, 600)
        cap = (share * total).numerator // (share * total).denominator
        upper = {n: min(cap, available[n]) for n in names}
        lower = {n: min(floor, upper[n]) for n in names}
        if sum(lower.values()) > total and sum(upper.values()) > total:
            with pytest.raises(ValueError):
                m.allocate(weights, available, total, share, floor)
            continue
        q = m.allocate(weights, available, total, share, floor)
        assert sum(q.values()) == min(total, sum(upper.values()))
        for n in names:
            assert lower[n] <= q[n] <= upper[n] or sum(upper.values()) <= total
            assert q[n] <= upper[n]


# --- one department ----------------------------------------------------------------------------


def test_rank_by_ratings_then_id_and_keep_top_k():
    lines = [
        item(pid(5), rating=100),
        item(pid(9), rating=7),
        item(pid(3), rating=100),
        item(pid(1), rating=5),
        item(pid(2), rating=None),
    ]
    r = run_dept(jsonl(lines), k=3)
    assert r.candidates == [lines[2], lines[0], lines[1]]  # 100 (id 3), 100 (id 5), 7
    assert r.stats["eligible"] == 5 and r.stats["candidates_kept"] == 3
    assert r.eligible == [(pid(5), 100), (pid(9), 7), (pid(3), 100), (pid(1), 5), (pid(2), 0)]


def test_top_k_matches_a_full_sort():
    rng = random.Random(3)
    lines = [item(pid(i), rating=rng.randint(0, 50)) for i in rng.sample(range(10_000), 400)]
    r = run_dept(jsonl(lines), k=37, chunk=1000)

    def key(line: bytes):
        d = json.loads(line)
        return m.rank_key(d["rating_number"], d["parent_asin"])

    assert r.candidates == sorted(lines, key=key)[:37]


def test_rejection_reasons_in_order():
    lines = [
        item("bad-id"),
        item(None),
        item(pid(1), title="  "),
        item(pid(2), images=[]),
        item(pid(3), images=[img("x", "MAIN", large="")]),
        item(pid(4), price=None),
        item(pid(5), price="—"),
        item(pid(6), price="from 3.00", rating=2000),
        item(pid(7), price=0.0),
        item(pid(8)),  # in 2020
        item(pid(9)),  # eligible
    ]
    r = run_dept(jsonl(lines), asins_2020={pid(8)})
    s = r.stats
    assert s["rejected"] == {"no_id": 2, "no_title": 1, "no_photo": 2, "no_price": 4, "in_2020": 1}
    assert s["eligible"] == 1 and r.eligible == [(pid(9), 10)]
    assert s["price_from_otherwise_eligible"] == 1
    assert s["price_from_otherwise_eligible_1000_plus"] == 1
    assert s["items_scanned"] == 11


def test_duplicates_within_file_and_from_earlier_departments():
    lines = [
        item(pid(1), rating=1),
        item(pid(1), rating=999),  # same file, later: dropped
        item(pid(2), rating=5000),  # owned by an earlier department: dropped
        item(pid(3), price=None),
        item(pid(3), rating=4),  # first eligible occurrence of pid 3 is kept
    ]
    r = run_dept(jsonl(lines), owners={pid(2): "All_Beauty"})
    s = r.stats
    assert r.eligible == [(pid(1), 1), (pid(3), 4)]
    assert s["eligible_before_dedupe"] == 4
    assert s["duplicates_same_department"] == 1
    assert s["duplicates_earlier_department"] == {"All_Beauty": 1}
    assert s["eligible_1000_plus"] == 0


def test_counts_1000_plus_and_price_shapes():
    lines = [item(pid(1), rating=1000), item(pid(2), rating=999), item(pid(3), price="7.50")]
    s = run_dept(jsonl(lines)).stats
    assert s["eligible_1000_plus"] == 1
    assert s["price_shapes"] == {"number_positive": 2, "string_amount": 1}


def test_chunking_blank_lines_bad_json_and_no_final_newline():
    lines = [item(pid(1), rating=3), item(pid(2), rating=8)]
    data = lines[0] + b"\n\n{not json\n" + lines[1]  # no trailing newline
    one = run_dept(data, chunk=len(data))
    tiny = run_dept(data, chunk=1)
    assert one.candidates == tiny.candidates == [lines[1], lines[0]]
    assert one.stats["blank_lines"] == 1 and one.stats["bad_json_lines"] == 1
    assert one.stats["bad_json_offsets"] == [len(lines[0]) + 2]
    assert one.stats["items_scanned"] == 2


def test_candidates_are_verbatim_bytes():
    raw = (
        b'{"parent_asin": "B000000001", "title": "Caf\\u00e9  x", "price": 3, '
        b'"rating_number": 1, "images": [{"large": "https://m.media-amazon.com/i.jpg", '
        b'"variant": "MAIN"}]}'
    )
    r = run_dept(jsonl([raw]))
    assert r.candidates == [raw]


def test_size_and_hash_must_match():
    data = jsonl([item(pid(1))])
    with pytest.raises(RuntimeError, match="sha256"):
        run_dept(data, expected_sha256="0" * 64)
    with pytest.raises(RuntimeError, match="bytes"):
        run_dept(data, expected_size=len(data) + 1)


def test_parse_candidate_rejects_ineligible_lines():
    assert m.parse_candidate(item(pid(4), rating=12)) == (
        pid(4),
        12,
        f"https://m.media-amazon.com/images/I/{pid(4)}.jpg",
    )
    with pytest.raises(RuntimeError):
        m.parse_candidate(item(pid(4), price=None))


# --- tree --------------------------------------------------------------------------------------


def tree_entry(dept: str, size: int = 10, sha: str = "a" * 64) -> dict:
    return {
        "type": "file",
        "path": f"raw/meta_categories/meta_{dept}.jsonl",
        "size": size,
        "lfs": {"oid": sha, "size": size, "pointerSize": 134},
    }


def full_tree() -> list[dict]:
    return [tree_entry(d) for d in m.INCLUDED_DEPARTMENTS + m.EXCLUDED_DEPARTMENTS]


def test_check_tree_returns_included_files():
    files = m.check_tree(full_tree())
    assert list(files) == list(m.INCLUDED_DEPARTMENTS)
    assert files["Toys_and_Games"].path == "raw/meta_categories/meta_Toys_and_Games.jsonl"


@pytest.mark.parametrize(
    "mutate, match",
    [
        (lambda t: t.append(tree_entry("Shiny_New_Department")), "neither"),
        (lambda t: t.pop(0), "missing"),
        (lambda t: t.pop(-1), "missing"),
        (lambda t: t.append({"type": "directory", "path": "raw/meta_categories/x"}), "unexpected"),
        (
            lambda t: t.append({"type": "file", "path": "raw/meta_categories/README.md"}),
            "unexpected",
        ),
        (lambda t: t[0].update(lfs={}), "sha256"),
        (lambda t: t[0].update(size=11), "size"),
    ],
)
def test_check_tree_fails_loudly(mutate, match):
    tree = full_tree()
    mutate(tree)
    with pytest.raises(RuntimeError, match=match):
        m.check_tree(tree)


# --- streaming ---------------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, body: bytes, status: int, headers: dict, drop_after: int | None):
        self.body, self.status, self.headers, self.drop_after = body, status, headers, drop_after
        self.pos = 0

    def read(self, n: int) -> bytes:
        limit = len(self.body) if self.drop_after is None else self.drop_after
        if self.pos >= limit and self.drop_after is not None:
            raise ConnectionResetError("connection dropped")
        out = self.body[self.pos : min(self.pos + n, limit)]
        self.pos += len(out)
        return out

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_server(content: bytes, plan: list):
    """Each request takes the next plan entry: None (serve to the end), an int (drop after that
    many bytes), 'eof' (end early without an error), '200' (ignore the range), 'badrange' or
    an HTTPError code."""
    starts = []

    def opener(req, timeout):
        start = int(re.fullmatch(r"bytes=(\d+)-", req.get_header("Range")).group(1))
        starts.append(start)
        step = plan.pop(0) if plan else None
        body = content[start:]
        headers = {"Content-Range": f"bytes {start}-{len(content) - 1}/{len(content)}"}
        if isinstance(step, int) and step >= 400:
            raise urllib.error.HTTPError(req.full_url, step, "error", {}, None)
        if step == "200":
            return FakeResponse(content, 200, {}, None)
        if step == "badrange":
            headers = {"Content-Range": f"bytes 0-{len(content) - 1}/{len(content)}"}
        if step == "eof":
            return FakeResponse(body[:5], 206, headers, None)
        return FakeResponse(body, 206, headers, step if isinstance(step, int) else None)

    return opener, starts


def stream(content: bytes, plan: list, chunk: int = 64):
    opener, starts = fake_server(content, plan)
    sleeps = []
    out = b"".join(
        m.stream_chunks(
            "https://example.invalid/f",
            len(content),
            opener=opener,
            sleep=sleeps.append,
            log=lambda _msg: None,
            chunk_bytes=chunk,
        )
    )
    return out, starts, sleeps


def test_stream_resumes_with_range_after_drops():
    content = bytes(range(256)) * 4
    out, starts, sleeps = stream(content, [300, 200, None])
    assert out == content
    assert starts == [0, 300, 500]
    assert len(sleeps) == 2


def test_stream_resumes_after_early_eof_and_bad_ranges():
    content = b"x" * 1000
    out, starts, _ = stream(content, ["eof", "200", "badrange", 503, None])
    assert out == content
    assert starts == [0, 5, 5, 5, 5]


def test_stream_accepts_200_at_offset_zero():
    content = b"y" * 300
    out, starts, _ = stream(content, ["200"])
    assert out == content and starts == [0]


def test_stream_gives_up_after_consecutive_failures():
    with pytest.raises(urllib.error.HTTPError):
        stream(b"z" * 100, [503] * (m.HTTP_MAX_CONSECUTIVE_FAILURES + 1))


def test_stream_404_is_fatal_at_once():
    with pytest.raises(urllib.error.HTTPError):
        stream(b"z" * 100, [404, None])


def test_stream_progress_resets_the_failure_count():
    # 30 drops in a row, but each connection delivers 50 bytes first, so it never gives up.
    content = b"q" * 2000
    out, starts, sleeps = stream(content, [50] * 30, chunk=16)
    assert out == content
    assert starts[:3] == [0, 50, 100] and len(sleeps) == 30


# --- end to end (fake departments, no network) -------------------------------------------------

DEPTS = ["All_Beauty", "Amazon_Fashion", "Appliances"]


def fake_department_data() -> dict[str, list[bytes]]:
    beauty = [item(pid(i), rating=2000 + i) for i in range(1, 31)]
    beauty += [item(pid(100 + i), rating=i) for i in range(20)]
    fashion = [item(pid(200 + i), rating=1500) for i in range(10)]
    fashion += [item(pid(1), rating=5000)]  # also in All_Beauty: kept there
    fashion += [item(pid(300), price="from 9.00")]
    appliances = [item(pid(400 + i), rating=1000 + i) for i in range(60)]
    appliances += [item(pid(999))]  # in the 2020 catalog
    return {"All_Beauty": beauty, "Amazon_Fashion": fashion, "Appliances": appliances}


def fake_files(data: dict[str, list[bytes]]):
    blobs = {d: jsonl(lines) for d, lines in data.items()}
    files = {
        d: m.SourceFile(
            d, f"raw/meta_categories/meta_{d}.jsonl", len(b), hashlib.sha256(b).hexdigest()
        )
        for d, b in blobs.items()
    }
    return files, blobs


def config(tmp_path: Path, **kw):
    out = tmp_path / "out"
    base = dict(
        departments=list(DEPTS),
        total=60,
        cap_share=Fraction(1, 2),
        floor=5,
        k=40,
        work_dir=tmp_path / "work",
        manifest_path=out / m.MANIFEST_NAME,
        summary_path=out / m.SUMMARY_NAME,
        raw_path=out / m.RAW_NAME,
        project_2020=tmp_path / "unused.parquet",
        dry_run=True,
        overwrite=True,
    )
    base.update(kw)
    return m.Config(**base)


def fixed_now() -> datetime:
    return datetime(2026, 12, 7, tzinfo=UTC)


def run(cfg, files, blobs, opened=None):
    def open_stream(f):
        if opened is not None:
            opened.append(f.department)
        return chunked(blobs[f.department], 97)

    return m.run_selection(cfg, files, {pid(999)}, open_stream, log=lambda _m: None, now=fixed_now)


def test_end_to_end_outputs(tmp_path):
    files, blobs = fake_files(fake_department_data())
    cfg = config(tmp_path)
    summary = run(cfg, files, blobs)

    # weights (1,000+): Beauty 30, Fashion 10 (pid 1 deduped away), Appliances 60; cap 30, floor 5.
    deps = summary["departments"]
    assert {d: deps[d]["eligible_1000_plus"] for d in DEPTS} == {
        "All_Beauty": 30,
        "Amazon_Fashion": 10,
        "Appliances": 60,
    }
    assert {d: deps[d]["eligible"] for d in DEPTS} == {
        "All_Beauty": 50,
        "Amazon_Fashion": 10,
        "Appliances": 60,
    }
    quotas = {d: deps[d]["quota"] for d in DEPTS}
    assert quotas == m.allocate(
        {"All_Beauty": 30, "Amazon_Fashion": 10, "Appliances": 60},
        {"All_Beauty": 50, "Amazon_Fashion": 10, "Appliances": 60},
        60,
        Fraction(1, 2),
        5,
    )
    assert sum(quotas.values()) == 60 == summary["totals"]["taken"]
    assert summary["duplicates"]["earlier_department"] == 1
    assert summary["duplicates"]["pairs"] == [
        {"kept_in": "All_Beauty", "dropped_from": "Amazon_Fashion", "count": 1}
    ]
    assert deps["Appliances"]["rejected"]["in_2020"] == 1
    assert deps["Amazon_Fashion"]["price_from_otherwise_eligible"] == 1

    text = cfg.manifest_path.read_bytes()
    assert b"\r" not in text
    rows = list(csv.reader(io.StringIO(text.decode("utf-8"))))
    assert tuple(rows[0]) == m.MANIFEST_HEADER
    body = rows[1:]
    assert len(body) == 60
    keys = [(r[1], -int(r[2]), r[0]) for r in body]
    assert keys == sorted(keys)  # department, then rating desc, then id asc
    assert len({r[0] for r in body}) == 60
    assert pid(999) not in {r[0] for r in body}
    assert all(r[3].startswith("https://m.media-amazon.com/images/I/") for r in body)

    gz = cfg.raw_path.read_bytes()
    lines = gzip.decompress(gz).split(b"\n")
    assert lines[-1] == b""
    lines = lines[:-1]
    assert [json.loads(line)["parent_asin"] for line in lines] == [r[0] for r in body]
    every_line = {line for ls in fake_department_data().values() for line in ls}
    assert all(line in every_line for line in lines)  # verbatim
    out = summary["outputs"]
    assert out["raw_records"]["sha256"] == hashlib.sha256(gz).hexdigest()
    assert out["manifest"]["sha256"] == hashlib.sha256(text).hexdigest()
    assert json.loads(cfg.summary_path.read_text()) == summary
    assert summary["revision"] == m.REVISION and summary["dry_run"] is True


def test_resume_skips_done_departments_and_is_byte_identical(tmp_path):
    files, blobs = fake_files(fake_department_data())
    cfg = config(tmp_path)
    run(cfg, files, blobs)
    first = [p.read_bytes() for p in (cfg.manifest_path, cfg.raw_path, cfg.summary_path)]
    opened = []
    run(cfg, files, blobs, opened)
    assert opened == []
    again = [p.read_bytes() for p in (cfg.manifest_path, cfg.raw_path, cfg.summary_path)]
    assert again == first


def test_a_department_that_died_part_way_is_redone(tmp_path):
    files, blobs = fake_files(fake_department_data())
    cfg = config(tmp_path)
    run(cfg, files, blobs)
    first = cfg.manifest_path.read_bytes()
    ck = m.Checkpoints(cfg.work_dir)
    ck.paths("Appliances")["done"].unlink()
    ck.paths("Appliances")["candidates"].write_bytes(b"partial garbage")
    opened = []
    run(cfg, files, blobs, opened)
    assert opened == ["Appliances"]
    assert cfg.manifest_path.read_bytes() == first


def test_two_fresh_runs_give_identical_outputs(tmp_path):
    files, blobs = fake_files(fake_department_data())
    a = run(config(tmp_path / "a"), files, blobs)
    b = run(config(tmp_path / "b"), files, blobs)
    assert a["outputs"] == b["outputs"]


def test_checkpoint_from_another_department_list_is_refused(tmp_path):
    files, blobs = fake_files(fake_department_data())
    run(config(tmp_path), files, blobs)
    with pytest.raises(RuntimeError, match="other settings"):
        run(config(tmp_path, departments=["Amazon_Fashion", "Appliances"]), files, blobs)


def test_changed_checkpoint_file_is_refused(tmp_path):
    files, blobs = fake_files(fake_department_data())
    cfg = config(tmp_path)
    run(cfg, files, blobs)
    path = m.Checkpoints(cfg.work_dir).paths("All_Beauty")["eligible"]
    path.write_bytes(gzip.compress(b"B000000001\t1\n"))
    with pytest.raises(RuntimeError, match="changed"):
        run(cfg, files, blobs)


def test_a_finished_selection_needs_overwrite(tmp_path):
    files, blobs = fake_files(fake_department_data())
    run(config(tmp_path), files, blobs)
    with pytest.raises(FileExistsError):
        run(config(tmp_path, overwrite=False, dry_run=False), files, blobs)


def test_outputs_from_a_run_that_died_while_writing_are_replaced(tmp_path):
    files, blobs = fake_files(fake_department_data())
    cfg = config(tmp_path, overwrite=False, dry_run=False)
    cfg.raw_path.parent.mkdir(parents=True)
    cfg.raw_path.write_bytes(b"half written")
    cfg.manifest_path.write_bytes(b"half written")
    summary = run(cfg, files, blobs)
    assert (
        summary["outputs"]["raw_records"]["sha256"]
        == hashlib.sha256(cfg.raw_path.read_bytes()).hexdigest()
    )


def test_real_mode_fails_when_quotas_cannot_reach_the_total(tmp_path):
    files, blobs = fake_files(fake_department_data())
    cfg = config(tmp_path, cap_share=Fraction(1, 5), floor=0, total=100, k=40, dry_run=False)
    with pytest.raises(RuntimeError, match="cap binds"):
        run(cfg, files, blobs)


def test_k_must_cover_the_cap(tmp_path):
    files, blobs = fake_files(fake_department_data())
    with pytest.raises(ValueError, match="cap"):
        run(config(tmp_path, k=10), files, blobs)


def test_gzip_output_is_deterministic():
    a = m._gzip_lines([b"one", b"two"], level=9)
    b = m._gzip_lines([b"one", b"two"], level=9)
    assert a == b
    assert gzip.decompress(a[0]) == b"one\ntwo\n"
    assert a[1] == hashlib.sha256(b"one\ntwo\n").hexdigest() and a[2] == 2


# --- CLI ---------------------------------------------------------------------------------------


def test_real_run_uses_the_pinned_settings_and_paths():
    cfg = m.parse_config([])
    assert not cfg.dry_run and not cfg.overwrite
    assert cfg.departments == list(m.INCLUDED_DEPARTMENTS)
    assert (cfg.total, cfg.cap_share, cfg.floor, cfg.cap) == (75_000, Fraction(3, 20), 500, 11_250)
    assert cfg.manifest_path == REPO / "manifests" / "extended-2023.csv"
    assert cfg.summary_path == REPO / "manifests" / "extended-2023-summary.json"
    assert cfg.raw_path == REPO / "data" / "raw" / "2023" / "extended-2023-raw.jsonl.gz"
    assert cfg.work_dir == REPO / "data" / "raw" / "2023" / "selection-work"


def test_dry_run_needs_its_own_dirs(tmp_path):
    with pytest.raises(SystemExit):
        m.parse_config(["--departments", "All_Beauty", "--total", "100"])
    with pytest.raises(SystemExit):
        m.parse_config(["--total", "100", "--work-dir", str(tmp_path)])
    with pytest.raises(SystemExit):
        m.parse_config(
            ["--total", "100", "--work-dir", str(m.DEFAULT_WORK_DIR), "--out-dir", str(tmp_path)]
        )
    with pytest.raises(SystemExit):
        m.parse_config(
            [
                "--total",
                "100",
                "--work-dir",
                str(tmp_path),
                "--out-dir",
                str(m.DEFAULT_MANIFEST_DIR),
            ]
        )
    cfg = m.parse_config(
        [
            "--departments",
            "Appliances,All_Beauty",
            "--total",
            "2000",
            "--cap-share",
            "0.6",
            "--work-dir",
            str(tmp_path / "w"),
            "--out-dir",
            str(tmp_path / "o"),
        ]
    )
    assert cfg.dry_run and cfg.departments == ["All_Beauty", "Appliances"]
    assert cfg.cap_share == Fraction(3, 5) and cfg.cap == 1200 and cfg.floor == 500
    assert cfg.manifest_path == (tmp_path / "o").resolve() / "extended-2023.csv"


def test_cli_rejects_unknown_or_excluded_departments(tmp_path):
    for dept in ("Books", "Nope"):
        with pytest.raises(SystemExit):
            m.parse_config(
                [
                    "--departments",
                    dept,
                    "--work-dir",
                    str(tmp_path / "w"),
                    "--out-dir",
                    str(tmp_path),
                ]
            )
