"""Code-written comparison evidence and conservative checks on partner report prose.

F37: a statistic over any converted offer says so at its start ("Approximate USD comparison"),
with how many of its offers were converted, and writes its figures with the approximate mark
(`approx_usd`); a retained offer gives the merchant's own quote first. No exchange-rate values or
timestamps reach the report text.
"""

import re
from dataclasses import dataclass

from nackshop.contracts.partners import PartnerProduct
from nackshop.contracts.pricing import Listing, PriceStats
from nackshop.partners.fx import RATE_SOURCE, approx_usd
from nackshop.partners.pricing import ConvertedListing, PreparedPartnerListings, converted_note

# Model prose cannot become a new source of monetary/statistical evidence in the main thread.
# Product names may contain digits, but quantities/prices and their paraphrases belong to code.
_NUMBER = re.compile(
    r"\d|[$€£¥%]|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"hundred|thousand|million|half|double|twice|both|all|each|every)\b",
    re.I,
)
_FINANCIAL = re.compile(
    r"\b(?:price\w*|cost\w*|cheap\w*|lowest|highest|median|average|mean|minimum|maximum|"
    r"discount\w*|saving\w*|percent\w*|dollars?|euros?|pounds?|yen|free|USD|EUR|GBP|CAD|"
    r"JPY|CNY|INR|converted|conversion|exchange|rate|best\s+deal)\b",
    re.I,
)


def qualitative_text(text: str) -> str:
    """The model's qualitative draft is optional; all quantitative sections are code-written.

    This is a conservative lexical filter, not proof of semantic truth or prompt-injection
    resistance. Model evaluation is still required. Suspicious text is replaced, not repaired
    with another model call, and raw draft text is never signed into the final report.
    """
    if (
        not text.strip()
        or len(text) > 1500
        or _NUMBER.search(text)
        or _FINANCIAL.search(text)
        or "http" in text.lower()
        or any(label in text for label in ("same_new", "same_used", "not_comparable"))
    ):
        return "Review the returned merchant listings and their configuration and condition."
    return text.strip()


@dataclass(frozen=True)
class Comparison:
    records: tuple[PartnerProduct, ...]
    target: Listing
    prepared: PreparedPartnerListings
    candidates: tuple[Listing, ...]
    stats: tuple[PriceStats, ...]
    omitted: int

    def current(self, records: dict[str, PartnerProduct]) -> bool:
        return all(records.get(p.partner_id) == p for p in self.records)

    def _kept(self, stats: PriceStats) -> list[ConvertedListing]:
        by_id = {entry.listing.listing_id: entry for entry in self.prepared.entries}
        return [by_id[key] for key in stats.kept_ids if key in by_id]

    def tool_result(self) -> dict:
        # No raw per-candidate judgments/reasons in reports or later model messages.
        return {
            "status": "ok",
            "target": self.target.title,
            "currency": "USD",
            "stats": [s.model_dump(mode="json") for s in self.stats],
            "converted_offers_in_stats": [
                sum(entry.fx_rate is not None for entry in self._kept(s)) for s in self.stats
            ],
            "fx_excluded": len(self.prepared.excluded),
            "omitted_by_limit": self.omitted,
        }

    def _statistic(self, stats: PriceStats, kept: list[ConvertedListing]) -> str:
        """The statistic line. Over any converted offer, it opens with "Approximate USD
        comparison" and the count converted, and every figure carries the approximate mark."""
        converted = [entry for entry in kept if entry.fx_rate is not None]
        if not converted:
            return (
                f"{stats.basis.capitalize()} comparison in USD: {stats.count} distinct offers; "
                f"lowest {stats.lowest:.2f}, median {stats.median:.2f}, "
                f"highest {stats.highest:.2f}."
            )
        dates = ", ".join(sorted({entry.fx_rate.rate_date.isoformat() for entry in converted}))
        return (
            f"Approximate USD comparison, {stats.basis} offers: {len(converted)} of {stats.count} "
            f"offers converted at {RATE_SOURCE} ({dates}); lowest {approx_usd(stats.lowest)}, "
            f"median {approx_usd(stats.median)}, highest {approx_usd(stats.highest)}."
        )

    def text(self) -> str:
        parts = [f"Comparison relative to the observed listing: {self.target.title}."]
        parts.append(
            "Product and configuration equivalence is model-judged, not independently verified."
        )
        merchants = {offer.url: offer.merchant for p in self.records for offer in p.offers}
        any_converted = False
        for stats in self.stats:
            kept = self._kept(stats)
            if stats.refused:
                parts.append(f"{stats.basis.capitalize()} comparison: {stats.refused}")
            else:
                parts.append(self._statistic(stats, kept))
            for entry in kept:
                any_converted = any_converted or entry.fx_rate is not None
                name = merchants.get(entry.listing.url, "Partner merchant")
                parts.append(
                    f"Retained {stats.basis} offer: {name}; {entry.listing.title}; "
                    f"{converted_note(entry)}."
                )
        if any_converted:
            parts.append(
                f"Figures marked ≈ are approximate USD equivalents of the merchant's own price at "
                f"{RATE_SOURCE}, not merchant USD or checkout prices; state one only with the "
                "merchant's own price, as an approximation. "
                "Shipping, tax and payment fees are not added."
            )
        parts.append(
            f"Excluded {len(self.prepared.excluded)} offer records from this USD comparison "
            "because a usable USD conversion was unavailable; original currencies are retained."
        )
        if self.omitted:
            parts.append(
                f"An additional {self.omitted} USD offers were not judged "
                "because of the comparison limit."
            )
        return "\n".join(parts)
