"""Price statistics over judged listings: plain code, no model (Prices & Partners seat)."""

from typing import Literal

from nackshop.contracts.pricing import MIN_COMPARABLES, JudgedListing, Listing, PriceStats


def compute_price_stats(
    listings: list[Listing], judged: list[JudgedListing], basis: Literal["new", "used"]
) -> PriceStats:
    """Count, lowest, median and highest over the listings labelled `same_new` (basis "new") or
    `same_used` ("used"), never pooling listing years (refuse, or keep one year). Below
    MIN_COMPARABLES kept listings it refuses: the numbers are None and `refused` says why.

    Missing or contradictory judgments exclude an ID. Identical repeated listings count once;
    conflicting records for a kept ID, or mixed listing years, refuse the whole statistic.
    Prices come only from the input listings. Partner callers use prepare_partner_listings to
    supply native or reference-converted USD amounts with separate FX provenance: this shared
    contract has no currency field. This function makes no exchange-rate or model calls.

    Acceptance test: tests/acceptance/pricing/test_stats.py.
    """
    if basis not in ("new", "used"):
        raise ValueError("basis must be 'new' or 'used'")

    # A repeated model judgment must not inflate the sample or win by its position in the reply.
    labels_by_id: dict[str, set[str]] = {}
    for judgment in judged:
        labels_by_id.setdefault(judgment.listing_id, set()).add(judgment.label)
    target_label = "same_new" if basis == "new" else "same_used"
    matching = [
        listing for listing in listings if labels_by_id.get(listing.listing_id) == {target_label}
    ]

    refused = None
    if len({listing.listed_year for listing in matching}) > 1:
        # This function has no target year with which to choose one of the periods.
        refused = (
            "Cannot combine listing years or historical catalog prices with live partner prices."
        )
        matching = []

    unique: dict[str, Listing] = {}
    for listing in matching:
        previous = unique.get(listing.listing_id)
        if previous is not None and previous != listing:
            refused = (
                "Conflicting records share a comparable listing ID; resolve them before pricing."
            )
            unique.clear()
            break
        unique[listing.listing_id] = listing

    kept = list(unique.values())
    prices = sorted(listing.price for listing in kept)
    if refused is None and len(kept) < MIN_COMPARABLES:
        refused = f"Need {MIN_COMPARABLES} distinct {basis} comparables; found {len(kept)}."

    middle_price = None
    if refused is None:
        middle = len(prices) // 2
        middle_price = prices[middle]
        if len(prices) % 2 == 0:
            lower, upper = prices[middle - 1], prices[middle]
            # Both prices are positive and finite; this midpoint avoids an overflowing sum.
            middle_price = lower + (upper - lower) / 2

    return PriceStats(
        basis=basis,
        listed_year=kept[0].listed_year if kept else None,
        count=len(kept),
        lowest=prices[0] if refused is None else None,
        median=middle_price,
        highest=prices[-1] if refused is None else None,
        kept_ids=[listing.listing_id for listing in kept],
        refused=refused,
    )
