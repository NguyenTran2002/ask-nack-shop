"""Price statistics over judged listings: plain code, no model (Prices & Partners seat)."""

from typing import Literal

from nackshop.contracts.pricing import JudgedListing, Listing, PriceStats
from nackshop.contracts.stub import stub


@stub
def compute_price_stats(
    listings: list[Listing], judged: list[JudgedListing], basis: Literal["new", "used"]
) -> PriceStats:
    """Count, lowest, median and highest over the listings labelled `same_new` (basis "new") or
    `same_used` ("used"), never pooling listing years (refuse, or keep one year). Below
    MIN_COMPARABLES kept listings it refuses: the numbers are None and `refused` says why.

    Acceptance test: tests/acceptance/pricing/test_stats.py.
    """
    raise NotImplementedError
