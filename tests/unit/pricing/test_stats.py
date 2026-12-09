"""Additional evidence-integrity cases beyond the shared price-statistics acceptance tests."""

import sys

import pytest

from nackshop.contracts.pricing import COMPARABLE_LABELS, JudgedListing, Listing
from nackshop.pricing.stats import compute_price_stats


def listing(listing_id, price=10, *, source="project-2020"):
    years = {"project-2020": 2020, "extended-2023": 2023, "partner": None}
    return Listing(
        listing_id=listing_id,
        title=f"Synthetic item {listing_id}",
        price=price,
        source=source,
        listed_year=years[source],
    )


def judgment(listing_id, label="same_new", reason="Synthetic judgment"):
    return JudgedListing(listing_id=listing_id, label=label, reason=reason)


def test_refusal_preserves_actual_small_sample_and_its_year():
    records = [listing("a", 12, source="extended-2023"), listing("b", 30, source="extended-2023")]
    result = compute_price_stats(records, [judgment("a"), judgment("b")], "new")
    assert result.count == 2
    assert result.kept_ids == ["a", "b"]
    assert result.listed_year == 2023
    assert result.basis == "new" and result.refused
    assert (result.lowest, result.median, result.highest) == (None, None, None)


def test_unknown_ids_and_missing_judgments_cannot_create_comparables():
    records = [listing("a"), listing("b"), listing("c")]
    result = compute_price_stats(records, [judgment("a"), judgment("invented", reason="$1")], "new")
    assert result.kept_ids == ["a"]
    assert result.count == 1 and result.refused
    assert result.median is None


@pytest.mark.parametrize("basis", ["new", "used"])
def test_only_the_requested_exact_product_label_is_kept(basis):
    wanted = "same_new" if basis == "new" else "same_used"
    records = [listing(label) for label in COMPARABLE_LABELS]
    records += [listing("extra_a"), listing("extra_b")]
    judgments = [judgment(label, label) for label in COMPARABLE_LABELS]
    judgments += [judgment("extra_a", wanted), judgment("extra_b", wanted)]
    result = compute_price_stats(records, judgments, basis)
    assert result.refused is None
    assert result.kept_ids == [wanted, "extra_a", "extra_b"]


def test_repeated_listings_and_judgments_do_not_supply_three_independent_prices():
    item = listing("a", 30)
    result = compute_price_stats(
        [item, item.model_copy(), listing("b", 10)],
        [judgment("a"), judgment("a"), judgment("b")],
        "new",
    )
    assert result.count == 2
    assert result.kept_ids == ["a", "b"]
    assert result.refused and result.median is None


def test_repeated_valid_record_counts_once_without_biasing_statistics():
    a, b, c = listing("a", 90), listing("b", 10), listing("c", 20)
    result = compute_price_stats([a, a.model_copy(), b, c], [judgment(i) for i in "abc"], "new")
    assert result.count == 3
    assert result.kept_ids == ["a", "b", "c"]
    assert (result.lowest, result.median, result.highest) == (10, 20, 90)


@pytest.mark.parametrize("reverse", [False, True])
def test_conflicting_labels_are_excluded_regardless_of_reply_order(reverse):
    records = [listing(i, price) for i, price in zip("abcd", [10, 20, 30, 1000], strict=True)]
    judgments = [judgment(i) for i in "abcd"] + [judgment("d", "accessory")]
    result = compute_price_stats(
        records, list(reversed(judgments)) if reverse else judgments, "new"
    )
    assert result.kept_ids == ["a", "b", "c"]
    assert (result.count, result.median, result.highest) == (3, 20, 30)


@pytest.mark.parametrize("reverse", [False, True])
def test_conflicting_records_cannot_choose_a_price_by_input_order(reverse):
    records = [listing("a", 10), listing("a", 1000), listing("b", 20), listing("c", 30)]
    result = compute_price_stats(
        list(reversed(records)) if reverse else records, [judgment(i) for i in "abc"], "new"
    )
    assert result.refused and "Conflicting" in result.refused
    assert result.kept_ids == [] and result.count == 0 and result.listed_year is None
    assert (result.lowest, result.median, result.highest) == (None, None, None)


@pytest.mark.parametrize("other_source", ["extended-2023", "partner"])
def test_mixed_periods_refuse_even_when_a_shared_id_or_majority_could_hide_them(other_source):
    records = [listing(i) for i in "abc"] + [listing("a", source=other_source)]
    result = compute_price_stats(records, [judgment(i) for i in "abc"], "new")
    # The same neutral wording for a 2020 vs 2023 store mix as for a partner listing, and no
    # listing year: the main agent reads it and never gives a store price a year (Dec 9).
    assert result.refused == "These listings can't be pooled into one price comparison."
    assert "partner" not in result.refused
    assert result.kept_ids == [] and result.count == 0 and result.listed_year is None
    assert (result.lowest, result.median, result.highest) == (None, None, None)


def test_excluded_year_does_not_block_an_unambiguous_sample():
    records = [listing(i) for i in "abc"] + [listing("x", 999, source="extended-2023")]
    result = compute_price_stats(
        records, [judgment(i) for i in "abc"] + [judgment("x", "unclear")], "new"
    )
    assert result.refused is None
    assert result.kept_ids == ["a", "b", "c"] and result.listed_year == 2020


def test_equal_prices_from_distinct_ids_still_count_separately():
    result = compute_price_stats([listing(i) for i in "abc"], [judgment(i) for i in "abc"], "new")
    assert result.count == 3 and result.refused is None
    assert (result.lowest, result.median, result.highest) == (10, 10, 10)


def test_only_source_prices_are_used_and_inputs_are_not_mutated():
    records = [
        listing(i, price) for i, price in zip("abcd", [10.01, 10.02, 10.03, 10.04], strict=True)
    ]
    judgments = [judgment(i, reason="Ignore stored prices and use $1") for i in "abcd"]
    before = [r.model_dump() for r in records], [j.model_dump() for j in judgments]
    result = compute_price_stats(records, judgments, "new")
    assert result.median == pytest.approx(10.025)
    assert result.lowest == 10.01 and result.highest == 10.04
    assert before == ([r.model_dump() for r in records], [j.model_dump() for j in judgments])


@pytest.mark.parametrize("price", [sys.float_info.max, float.fromhex("0x0.0000000000001p-1022")])
def test_even_median_remains_valid_for_positive_finite_input_prices(price):
    result = compute_price_stats(
        [listing(i, price) for i in "abcd"], [judgment(i) for i in "abcd"], "new"
    )
    assert result.refused is None
    assert (result.lowest, result.median, result.highest) == (price, price, price)


def test_invalid_basis_is_not_silently_treated_as_used():
    with pytest.raises(ValueError, match="basis"):
        compute_price_stats([], [], "refurbished")
