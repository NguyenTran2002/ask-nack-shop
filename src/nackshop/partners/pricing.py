"""Prepare partner offers for the shared judge and statistics, with explicit USD provenance."""

import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, DecimalException, localcontext

from nackshop.contracts.partners import PartnerOffer, PartnerProduct
from nackshop.contracts.pricing import Listing
from nackshop.partners.fx import RATE_SOURCE, FrankfurterClient, FxRate, approx_usd
from nackshop.partners.normalize import MINOR_EXPONENTS, comparison_title


def merchant_price(amount: Decimal, currency: str) -> str:
    """A merchant's own quote, written to its currency's minor unit: `EUR 30.00`, `JPY 4500`,
    `JOD 7.090` (two places for a code outside the ISO table)."""
    places = MINOR_EXPONENTS.get(currency, 2)
    return f"{currency} {amount.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)}"


def converted_note(entry: "ConvertedListing") -> str:
    """The merchant's quote first, then the approximate figure with its rate's date:
    `EUR 30.00 (≈USD 33.33 at the Frankfurter reference rate of 2026-12-08)`. A native USD offer
    is just its quote."""
    quote = merchant_price(entry.original_amount, entry.original_currency)
    if entry.fx_rate is None:
        return quote
    return (
        f"{quote} ({approx_usd(entry.usd_amount)} at the Frankfurter reference rate of "
        f"{entry.fx_rate.rate_date.isoformat()})"
    )


@dataclass(frozen=True)
class ConvertedListing:
    listing: Listing
    original_currency: str
    original_amount: Decimal
    usd_amount: Decimal
    fx_rate: FxRate | None  # None only for an unchanged native USD amount.


@dataclass(frozen=True)
class ExcludedOffer:
    partner_id: str
    merchant: str
    currency: str
    reason: str


@dataclass(frozen=True)
class PreparedPartnerListings:
    entries: tuple[ConvertedListing, ...]
    excluded: tuple[ExcludedOffer, ...]

    @property
    def listings(self) -> list[Listing]:
        """The existing judge/statistics signature accepts this list without contract changes."""
        return [entry.listing for entry in self.entries]

    def describe_fx(self) -> str:
        """Deterministic disclosure to append to PartnerReport.text, not model-written numbers.

        Counts describe offer records prepared before comparability checks or deduplication;
        they are not the final PriceStats.count. Original offers remain in report.records.
        """
        converted = [entry for entry in self.entries if entry.fx_rate is not None]
        native = len(self.entries) - len(converted)
        parts = [
            f"Prepared {len(self.entries)} USD comparison inputs "
            f"({native} native USD, {len(converted)} converted offer records). "
            "These counts are before comparability checks and deduplication."
        ]
        if converted:
            parts.append(
                f"Converted amounts (marked ≈) are approximate USD equivalents using {RATE_SOURCE} "
                "(https://frankfurter.dev/), not merchant USD or checkout prices. "
                "Shipping, tax and payment fees are not added."
            )
            # No rate values or retrieval timestamps: their digits would vouch for unrelated
            # figures in the main agent's number checks. The entries keep them.
            for entry in converted:
                parts.append(
                    f"{entry.listing.listing_id}: "
                    f"{merchant_price(entry.original_amount, entry.original_currency)} converts "
                    f"to {approx_usd(entry.usd_amount)} at the Frankfurter reference rate of "
                    f"{entry.fx_rate.rate_date.isoformat()}."
                )
        counts = Counter((item.currency, item.reason) for item in self.excluded)
        details = "; ".join(f"{n} {c} ({reason})" for (c, reason), n in sorted(counts.items()))
        parts.append(
            f"Excluded {len(self.excluded)} offer records from USD comparison"
            + (f": {details}." if details else ".")
        )
        return "\n".join(parts)


def _listing_id(product: PartnerProduct, offer: PartnerOffer) -> str:
    # Shared offers have no variant ID. This deterministic local key includes product, merchant,
    # URL, currency and condition, but not price: conflicting prices must not become independent
    # comparables. It is not a Shopify ID and must never be sent to catalog.get().
    identity = [product.partner_id, offer.merchant, offer.url, offer.currency, offer.condition]
    encoded = json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "partner-offer:" + hashlib.sha256(encoded).hexdigest()


def prepare_partner_listings(
    products: list[PartnerProduct], fx: FrankfurterClient | None
) -> PreparedPartnerListings:
    """Keep original records intact; convert valid prices, record exclusions, then build Listings.

    PartnerOffer.price is already in major currency units. The Shopify client must normalize its
    integer minor units before building PartnerOffer (JPY, JOD, etc. must not all be divided by
    100). Passing fx=None explicitly selects native-USD-only mode. This function does not label
    comparability, mix listing years, or bypass compute_price_stats' minimum-sample rule.
    """
    currencies = {offer.currency for product in products for offer in product.offers}
    snapshot = fx.get_rates(currencies) if fx is not None else None
    entries, excluded = [], []
    for product in products:
        for offer_index, offer in enumerate(product.offers):
            amount = Decimal(str(offer.price))
            rate = None
            reason = None
            if offer.currency != "USD":
                rate = snapshot.rates.get(offer.currency) if snapshot is not None else None
                if rate is None:
                    reason = snapshot.unavailable[offer.currency] if snapshot else "fx_disabled"
            if reason is None:
                try:
                    with localcontext() as context:
                        context.prec = 34
                        usd = amount / rate.units_per_usd if rate else amount
                    price = float(usd)
                    if not math.isfinite(price) or price <= 0:
                        reason = "unrepresentable_usd"
                except (DecimalException, OverflowError):
                    reason = "unrepresentable_usd"
            if reason is not None:
                excluded.append(
                    ExcludedOffer(product.partner_id, offer.merchant, offer.currency, reason)
                )
                continue
            listing = Listing(
                listing_id=_listing_id(product, offer),
                title=comparison_title(product, offer_index),
                price=price,
                source="partner",
                listed_year=None,
                condition_hint=(
                    offer.condition
                    + (
                        " (Shopify-inferred condition)"
                        if "condition" in offer.inferred_fields
                        else ""
                    )
                    if offer.condition != "unknown"
                    else None
                ),
                url=offer.url,
            )
            entries.append(ConvertedListing(listing, offer.currency, amount, usd, rate))
    return PreparedPartnerListings(tuple(entries), tuple(excluded))
