"""Code-written comparison evidence and conservative checks on partner report prose."""

import re
from dataclasses import dataclass

from nackshop.contracts.partners import PartnerProduct
from nackshop.contracts.pricing import Listing, PriceStats
from nackshop.partners.pricing import PreparedPartnerListings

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

    def tool_result(self) -> dict:
        # No raw per-candidate judgments/reasons in reports or later model messages.
        return {
            "status": "ok",
            "target": self.target.title,
            "currency": "USD",
            "stats": [s.model_dump(mode="json") for s in self.stats],
            "fx_excluded": len(self.prepared.excluded),
            "omitted_by_limit": self.omitted,
        }

    def text(self) -> str:
        parts = [f"Comparison relative to the observed listing: {self.target.title}."]
        parts.append(
            "Product and configuration equivalence is model-judged, not independently verified."
        )
        by_id = {entry.listing.listing_id: entry for entry in self.prepared.entries}
        merchants = {offer.url: offer.merchant for p in self.records for offer in p.offers}
        used_entries = {}
        for stats in self.stats:
            if stats.refused:
                parts.append(f"{stats.basis.capitalize()} comparison: {stats.refused}")
            else:
                parts.append(
                    f"{stats.basis.capitalize()} comparison in USD: {stats.count} distinct offers; "
                    f"lowest {stats.lowest:.2f}, median {stats.median:.2f}, "
                    f"highest {stats.highest:.2f}."
                )
            for key in stats.kept_ids:
                if key in by_id:
                    entry = by_id[key]
                    used_entries[key] = entry
                    name = merchants.get(entry.listing.url, "Partner merchant")
                    parts.append(
                        f"Retained {stats.basis} offer: {name}; {entry.listing.title}; "
                        f"{entry.original_amount} {entry.original_currency}."
                    )
        converted = [entry for entry in used_entries.values() if entry.fx_rate is not None]
        if converted:
            parts.append(
                "Converted values are approximate USD equivalents using Frankfurter reference "
                "rates, not merchant USD or checkout prices. "
                "Shipping, tax and payment fees are not added."
            )
            for entry in converted:
                rate = entry.fx_rate
                name = merchants.get(entry.listing.url, "Partner merchant")
                parts.append(
                    f"{name}: {entry.original_amount} {entry.original_currency} is approximately "
                    f"USD {entry.listing.price:.2f}; 1 USD = {rate.units_per_usd} {rate.currency}; "
                    f"reference date {rate.rate_date.isoformat()}, "
                    f"retrieved {rate.fetched_at.isoformat()}; "
                    f"source {rate.source}."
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
