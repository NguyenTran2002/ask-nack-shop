"""Acceptance: price statistics (`compute_price_stats`) and the store's `price_stats` tool.

`compute_price_stats` is plain code: count, lowest, median and highest over the listings judged
the same product, new (`same_new`) or used (`same_used`); it refuses below MIN_COMPARABLES kept
listings and never mixes new with used, nor one listing year with another. The tests use only
labels whose meaning is not in doubt (`same_new`, `same_used`, and labels no price statistic
keeps: `not_comparable`, `accessory`, `different_model`).

`price_stats` runs on `FixtureRetriever` (the fixture records, both catalogs) and a `ScriptedLLM`
whose judge reply labels every fixture product: the comparables group (`COMPARABLE_GROUP`, five
listings of one helmet, all 2020) `same_new`, everything else `not_comparable`. Labels for IDs the
judge wasn't given are dropped (tests/acceptance/pricing/test_judge.py), so the reply fits
whatever candidates the tool picks. Each test skips with `STUB:` while its target is a stub.
"""

import json
import statistics

import pytest

from nackshop.contracts.pricing import (
    MIN_COMPARABLES,
    ComparableLabel,
    JudgedListing,
    Listing,
    PriceStats,
    PriceStatsRequest,
)
from nackshop.contracts.products import LISTED_YEAR
from nackshop.pricing.stats import compute_price_stats
from nackshop.pricing.tool import price_stats
from nackshop.testing import (
    COMPARABLE_GROUP,
    FixtureRetriever,
    ScriptedLLM,
    ScriptedReply,
    fixture_colors,
    fixture_records,
)
from nackshop.testing.acceptance import skip_if_stub

MODEL = "test/judge-model"


def _listing(listing_id: str, price: float, source: str = "project-2020") -> Listing:
    year = None if source == "partner" else LISTED_YEAR[source]
    return Listing(
        listing_id=listing_id,
        title=f"Listing {listing_id}",
        price=price,
        source=source,
        listed_year=year,
    )


def _judged(labels: dict[str, ComparableLabel]) -> list[JudgedListing]:
    return [JudgedListing(listing_id=i, label=label, reason="test") for i, label in labels.items()]


def _all_new(listings: list[Listing]) -> list[JudgedListing]:
    return _judged({listing.listing_id: "same_new" for listing in listings})


def _numbers(stats: PriceStats) -> tuple:
    return (stats.lowest, stats.median, stats.highest)


def _assert_refused(stats: PriceStats) -> None:
    assert isinstance(stats, PriceStats)
    assert stats.refused and stats.refused.strip()
    assert _numbers(stats) == (None, None, None)
    assert stats.count < MIN_COMPARABLES


# --- compute_price_stats ----------------------------------------------------------------------


def test_the_median_of_an_even_count_is_the_middle_pair_mean():
    skip_if_stub(compute_price_stats)
    listings = [_listing(f"n{i}", price) for i, price in enumerate([40, 10, 30, 20])]

    stats = compute_price_stats(listings, _all_new(listings), "new")

    assert isinstance(stats, PriceStats)
    assert stats.refused is None
    assert stats.basis == "new"
    assert stats.count == 4
    assert set(stats.kept_ids) == {"n0", "n1", "n2", "n3"}
    assert _numbers(stats) == (10, 25, 40)
    assert stats.listed_year == 2020


def test_the_median_of_an_odd_count_is_the_middle_value():
    skip_if_stub(compute_price_stats)
    listings = [_listing(f"n{i}", price) for i, price in enumerate([90, 10, 20])]

    stats = compute_price_stats(listings, _all_new(listings), "new")

    assert _numbers(stats) == (10, 20, 90)


@pytest.mark.parametrize(
    ("labels", "basis"),
    [
        ({"a": "same_new", "b": "same_new", "c": "same_used", "d": "not_comparable"}, "new"),
        ({"a": "same_used", "b": "same_used", "c": "same_new", "d": "same_new"}, "used"),
        ({"a": "accessory", "b": "different_model", "c": "not_comparable"}, "new"),
        ({}, "new"),
    ],
    ids=["two new", "two used", "none kept", "nothing judged"],
)
def test_it_refuses_below_three_kept_listings(labels, basis):
    skip_if_stub(compute_price_stats)
    listings = [_listing(i, 10 + n) for n, i in enumerate("abcd")]

    _assert_refused(compute_price_stats(listings, _judged(labels), basis))


def test_it_never_mixes_new_and_used():
    skip_if_stub(compute_price_stats)
    prices = {"n1": 10, "n2": 20, "n3": 30, "u1": 5, "u2": 6, "u3": 7, "x1": 1, "x2": 1000}
    labels: dict[str, ComparableLabel] = {
        "n1": "same_new",
        "n2": "same_new",
        "n3": "same_new",
        "u1": "same_used",
        "u2": "same_used",
        "u3": "same_used",
        "x1": "accessory",
        "x2": "different_model",
    }
    listings = [_listing(i, price) for i, price in prices.items()]

    new = compute_price_stats(listings, _judged(labels), "new")
    used = compute_price_stats(listings, _judged(labels), "used")

    assert (new.basis, set(new.kept_ids)) == ("new", {"n1", "n2", "n3"})
    assert _numbers(new) == (10, 20, 30)
    assert (used.basis, set(used.kept_ids)) == ("used", {"u1", "u2", "u3"})
    assert _numbers(used) == (5, 6, 7)


@pytest.mark.parametrize(
    ("source", "year"), [("project-2020", 2020), ("extended-2023", 2023), ("partner", None)]
)
def test_the_listed_year_is_the_listings_year(source, year):
    skip_if_stub(compute_price_stats)
    listings = [_listing(f"l{i}", price, source) for i, price in enumerate([12, 15, 19])]

    stats = compute_price_stats(listings, _all_new(listings), "new")

    assert stats.refused is None
    assert stats.listed_year == year


@pytest.mark.parametrize(
    "sources", [("project-2020", "extended-2023"), ("project-2020", "partner")], ids=str
)
def test_it_never_pools_listing_years(sources):
    """Three same_new listings from each of two years: it may refuse, or keep one year, but never
    computes a number over both."""
    skip_if_stub(compute_price_stats)
    first, second = sources
    listings = [_listing(f"a{i}", price, first) for i, price in enumerate([10, 20, 30])]
    listings += [_listing(f"b{i}", price, second) for i, price in enumerate([100, 200, 300])]
    by_id = {listing.listing_id: listing for listing in listings}

    stats = compute_price_stats(listings, _judged(dict.fromkeys(by_id, "same_new")), "new")

    if stats.refused is not None:
        assert _numbers(stats) == (None, None, None)
        return
    kept = [by_id[i] for i in stats.kept_ids]
    assert len(kept) == stats.count >= MIN_COMPARABLES
    assert {listing.listed_year for listing in kept} == {stats.listed_year}
    prices = [listing.price for listing in kept]
    assert _numbers(stats) == pytest.approx((min(prices), statistics.median(prices), max(prices)))


# --- price_stats (the tool) -------------------------------------------------------------------

TARGET = "B00M553N6G"  # in the comparables group


def _store() -> FixtureRetriever:
    records = fixture_records("project-2020") + fixture_records("extended-2023")
    return FixtureRetriever(records, fixture_colors())


def _judge_replies(same_new: set[str], copies: int = 3) -> list[ScriptedReply]:
    """A judge reply labelling every fixture product, repeated in case the tool judges in more
    than one call."""
    records = fixture_records("project-2020") + fixture_records("extended-2023")
    judgments = [
        {
            "listing_id": record.id,
            "label": "same_new" if record.id in same_new else "not_comparable",
            "reason": "scripted",
        }
        for record in records
    ]
    return [ScriptedReply(content=json.dumps({"judgments": judgments}))] * copies


def test_price_stats_over_the_comparables_group():
    skip_if_stub(price_stats)
    assert TARGET in COMPARABLE_GROUP
    llm = ScriptedLLM(_judge_replies(set(COMPARABLE_GROUP)))
    prices = {
        r.id: r.price.low for r in fixture_records("project-2020") if r.id in COMPARABLE_GROUP
    }

    stats = price_stats(PriceStatsRequest(product_id=TARGET), _store(), llm, model=MODEL)

    assert isinstance(stats, PriceStats)
    assert stats.refused is None
    assert stats.basis == "new"
    assert stats.count >= MIN_COMPARABLES
    assert set(stats.kept_ids) <= set(COMPARABLE_GROUP)
    assert stats.listed_year == 2020
    kept = [prices[i] for i in stats.kept_ids]
    assert _numbers(stats) == pytest.approx((min(kept), statistics.median(kept), max(kept)))
    assert stats.lowest <= stats.median <= stats.highest
    assert llm.requests, "the judge was never called"
    assert all(request.get("model") == MODEL for request in llm.requests)


def test_price_stats_refuses_when_fewer_than_three_are_same_new():
    """Only one other listing of the helmet is labelled same_new: fewer than three, even if the
    tool counts the target itself."""
    skip_if_stub(price_stats)
    other = next(pid for pid in COMPARABLE_GROUP if pid != TARGET)
    llm = ScriptedLLM(_judge_replies({other}))

    stats = price_stats(PriceStatsRequest(product_id=TARGET), _store(), llm, model=MODEL)

    _assert_refused(stats)
