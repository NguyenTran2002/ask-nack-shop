"""Synthetic conversions integrated with the real statistics and report contracts."""

import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from nackshop.agent.checks import evidence_numbers
from nackshop.agent.partners import render_report
from nackshop.contracts.partners import PartnerOffer, PartnerProduct, PartnerReport
from nackshop.contracts.pricing import JudgedListing
from nackshop.partners.fx import FrankfurterClient, approx_usd, split_approximate
from nackshop.partners.pricing import prepare_partner_listings
from nackshop.pricing.stats import compute_price_stats

NOW = datetime(2026, 12, 9, 2, 30, tzinfo=UTC)


def offer(merchant, price, currency="USD", condition="new"):
    return PartnerOffer(
        merchant=merchant,
        price=price,
        currency=currency,
        condition=condition,
        url=f"https://merchant.example/{merchant}",
        inferred_fields=["condition"],
    )


def product(*offers):
    return PartnerProduct(
        partner_id="synthetic-product",
        title="Synthetic model A",
        image_url=None,
        offers=list(offers),
        source="shopify",
    )


def rates_client(rates=None, *, status=200):
    calls = []
    rows = [
        {"base": "USD", "quote": c, "rate": r, "date": "2026-12-08"}
        for c, r in (rates or {"EUR": 2, "GBP": 0.5}).items()
    ]

    def respond(request):
        calls.append(request)
        return httpx.Response(status, json=rows)

    http = httpx.Client(transport=httpx.MockTransport(respond))
    return FrankfurterClient(http, clock=lambda: NOW), calls


def judgments(listings, label="same_new"):
    return [
        JudgedListing(listing_id=item.listing_id, label=label, reason="Synthetic")
        for item in listings
    ]


def test_conversion_direction_original_records_and_exact_provenance():
    original = product(offer("us", 30), offer("eu", 100, "EUR"), offer("uk", 20, "GBP"))
    before = original.model_dump_json()
    client, calls = rates_client()
    prepared = prepare_partner_listings([original], client)
    assert [item.price for item in prepared.listings] == [30, 50, 40]
    assert original.model_dump_json() == before
    eur = prepared.entries[1]
    assert eur.original_amount == Decimal("100") and eur.original_currency == "EUR"
    assert eur.usd_amount == Decimal("50") and eur.fx_rate.units_per_usd == 2
    assert eur.fx_rate.rate_date.isoformat() == "2026-12-08" and eur.fx_rate.fetched_at == NOW
    assert prepared.entries[0].fx_rate is None
    assert all(item.source == "partner" and item.listed_year is None for item in prepared.listings)
    assert all(
        item.condition_hint == "new (Shopify-inferred condition)" for item in prepared.listings
    )
    assert prepared.listings[1].url == original.offers[1].url
    assert len(calls) == 1 and not prepared.excluded


def test_converted_listings_work_with_existing_statistics_without_contract_changes():
    client, _ = rates_client()
    prepared = prepare_partner_listings(
        [product(offer("us", 30), offer("eu", 100, "EUR"), offer("uk", 20, "GBP"))], client
    )
    stats = compute_price_stats(prepared.listings, judgments(prepared.listings), "new")
    assert stats.refused is None and stats.count == 3 and stats.listed_year is None
    assert (stats.lowest, stats.median, stats.highest) == (30, 40, 50)


@pytest.mark.parametrize("status", [429, 503])
def test_outage_retains_only_native_usd_and_does_not_weaken_minimum_sample(status):
    client, calls = rates_client(status=status)
    original = product(offer("us1", 20), offer("us2", 30), offer("eu", 10, "EUR"))
    prepared = prepare_partner_listings([original], client)
    assert [item.price for item in prepared.listings] == [20, 30]
    assert len(prepared.excluded) == 1 and prepared.excluded[0].reason == "service_unavailable"
    assert original.offers[2].currency == "EUR" and original.offers[2].price == 10
    stats = compute_price_stats(prepared.listings, judgments(prepared.listings), "new")
    assert stats.count == 2 and stats.refused and stats.median is None
    assert len(calls) == 1
    assert "2 native USD, 0 converted" in prepared.describe_fx()
    assert "Excluded 1 offer records" in prepared.describe_fx()


def test_usd_only_fallback_still_produces_stats_when_three_comparables_remain():
    original = product(*(offer(f"us{i}", i * 10) for i in [1, 2, 3]), offer("eu", 1, "EUR"))
    prepared = prepare_partner_listings([original], None)
    stats = compute_price_stats(prepared.listings, judgments(prepared.listings), "new")
    assert (stats.count, stats.median, stats.refused) == (3, 20, None)
    assert prepared.excluded[0].reason == "fx_disabled"


def test_partial_coverage_drops_only_unconvertible_offers_and_discloses_counts():
    client, _ = rates_client({"EUR": 2})
    prepared = prepare_partner_listings(
        [
            product(
                offer("us", 20),
                offer("eu", 100, "EUR"),
                offer("a", 10, "ZZZ"),
                offer("b", 12, "ZZZ"),
            )
        ],
        client,
    )
    assert [item.price for item in prepared.listings] == [20, 50]
    assert len(prepared.excluded) == 2
    assert "2 ZZZ (missing_rate)" in prepared.describe_fx()


def test_cached_stale_rate_cannot_enter_the_statistics():
    client, _ = rates_client()
    client.clock = lambda: datetime(2026, 12, 12, tzinfo=UTC)
    prepared = prepare_partner_listings([product(offer("us", 20), offer("eu", 100, "EUR"))], client)
    assert [item.price for item in prepared.listings] == [20]
    assert prepared.excluded[0].reason == "stale_rate"


def test_native_usd_and_empty_products_make_no_request():
    client, calls = rates_client()
    assert prepare_partner_listings([], client).listings == []
    assert prepare_partner_listings([product()], client).listings == []
    prepared = prepare_partner_listings([product(offer("us", 10))], client)
    assert prepared.listings[0].price == 10 and not calls
    assert "0 converted" in prepared.describe_fx()
    assert "Excluded 0" in prepared.describe_fx()


def test_major_unit_jpy_and_jod_are_not_divided_by_one_hundred_again():
    client, _ = rates_client({"JPY": 100, "JOD": 0.709})
    prepared = prepare_partner_listings(
        [product(offer("jp", 10000, "JPY"), offer("jo", 7.09, "JOD"))], client
    )
    assert [entry.usd_amount for entry in prepared.entries] == [Decimal("100"), Decimal("10")]


def test_no_cent_rounding_before_statistics_and_no_cumulative_double_conversion():
    client, calls = rates_client({"EUR": 2})
    original = product(offer("a", 10.01, "EUR"), offer("b", 10.02, "EUR"), offer("c", 10.03, "EUR"))
    first = prepare_partner_listings([original], client)
    second = prepare_partner_listings([original], client)
    assert first == second and len(calls) == 1
    assert [e.usd_amount for e in first.entries] == [
        Decimal("5.005"),
        Decimal("5.01"),
        Decimal("5.015"),
    ]
    stats = compute_price_stats(first.listings, judgments(first.listings), "new")
    assert (stats.lowest, stats.median, stats.highest) == (5.005, 5.01, 5.015)


@pytest.mark.parametrize("price,rate", [(1e308, 1e-308), (1e-300, 1e300)])
def test_float_contract_overflow_and_underflow_exclude_the_affected_offer(price, rate):
    client, _ = rates_client({"EUR": rate})
    prepared = prepare_partner_listings(
        [product(offer("eu", price, "EUR"), offer("us", 20))], client
    )
    assert [item.price for item in prepared.listings] == [20]
    assert prepared.excluded[0].reason == "unrepresentable_usd"


def test_conditions_survive_conversion_and_are_still_filtered_by_the_judge_labels():
    client, _ = rates_client()
    original = product(
        offer("new1", 20),
        offer("new2", 60, "EUR"),
        offer("new3", 20, "GBP"),
        offer("used", 1, "EUR", "used"),
        offer("unknown", 1, "EUR", "unknown"),
    )
    prepared = prepare_partner_listings([original], client)
    listings = prepared.listings
    assert listings[-2].condition_hint == "used (Shopify-inferred condition)"
    assert listings[-1].condition_hint is None
    labels = (
        judgments(listings[:3])
        + judgments([listings[-2]], "same_used")
        + judgments([listings[-1]], "unclear")
    )
    result = compute_price_stats(listings, labels, "new")
    assert result.count == 3 and result.lowest == 20 and result.highest == 40


def test_offer_ids_are_stable_across_reordering_and_distinguish_merchants():
    a, b = offer("a", 10), offer("b", 10)
    forward = prepare_partner_listings([product(a, b)], None)
    reverse = prepare_partner_listings([product(b, a)], None)
    assert forward.listings[0].listing_id == reverse.listings[1].listing_id
    assert forward.listings[0].listing_id != forward.listings[1].listing_id
    assert all(len(item.listing_id) <= 200 for item in forward.listings)


def test_duplicate_offer_records_do_not_inflate_statistics():
    a = offer("a", 10)
    prepared = prepare_partner_listings([product(a, a.model_copy(), offer("b", 20))], None)
    result = compute_price_stats(prepared.listings, judgments(prepared.listings), "new")
    assert result.count == 2 and result.refused


def test_conflicting_prices_keep_the_same_identity_and_trigger_statistics_refusal():
    a = offer("a", 10)
    prepared = prepare_partner_listings(
        [product(a, a.model_copy(update={"price": 99}), offer("b", 20), offer("c", 30))], None
    )
    assert prepared.listings[0].listing_id == prepared.listings[1].listing_id
    result = compute_price_stats(prepared.listings, judgments(prepared.listings), "new")
    assert result.refused and "Conflicting" in result.refused


def test_disclosure_and_original_quotes_survive_the_existing_main_agent_report_serializer():
    client, _ = rates_client()
    original = product(offer("eu", 100, "EUR"), offer("missing", 10, "ZZZ"))
    prepared = prepare_partner_listings([original], client)
    report = PartnerReport(
        query_understood="Synthetic comparison",
        records=[original],
        text=prepared.describe_fx(),
        created_at=NOW,
        catalog_calls=0,
    )
    compact = json.loads(render_report(report))
    assert compact["text"] == prepared.describe_fx()
    assert "approximate USD equivalents" in compact["text"]
    assert "EUR 100.00 converts to ≈USD 50.00" in compact["text"]
    assert "Frankfurter reference rate of 2026-12-08" in compact["text"]
    assert "https://frankfurter.dev/" in compact["text"]
    assert "1 ZZZ (missing_rate)" in compact["text"]
    # No rate digits or retrieval timestamps: they would vouch for unrelated figures.
    assert "1 USD =" not in compact["text"] and "retrieved" not in compact["text"]
    exact, approximate = split_approximate(render_report(report))
    assert approximate == [Decimal("50.00")] and Decimal(50) not in evidence_numbers(exact)
    assert compact["records"][0]["offers"][0]["price"] == 100
    assert compact["records"][0]["offers"][0]["currency"] == "EUR"
    assert compact["records"][0]["offers"][1]["currency"] == "ZZZ"


# --- F37: the approximate-figure marker ----------------------------------------------------------


@pytest.mark.parametrize(
    ("amount", "text"),
    [(Decimal("33.3333"), "≈USD 33.33"), (5.005, "≈USD 5.01"), (Decimal("1234.5"), "≈USD 1234.50")],
)
def test_approx_usd_writes_cents_half_up(amount, text):
    assert approx_usd(amount) == text


def test_split_approximate_takes_only_marked_figures_out_of_the_exact_text():
    text = "EUR 30.00 (≈USD 33.33); lowest ≈USD 10.00, highest 45.00; 3 offers"
    exact, approximate = split_approximate(text)
    assert approximate == [Decimal("33.33"), Decimal("10.00")]
    assert len(exact) == len(text) and "33.33" not in exact and "10.00" not in exact
    assert {Decimal("30.00"), Decimal("45.00"), Decimal(3)} <= evidence_numbers(exact)
    assert split_approximate("no marks, $5.00") == ("no marks, $5.00", [])
