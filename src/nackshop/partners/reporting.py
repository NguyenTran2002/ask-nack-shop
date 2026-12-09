"""Code-written comparison evidence and conservative checks on partner report prose.

F37: a statistic over any converted offer says so at its start ("Approximate USD comparison"),
with how many of its offers were converted, and writes its figures with the approximate mark
(`approx_usd`); a retained offer gives the merchant's own quote first. No exchange-rate values or
timestamps reach the report text.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from nackshop.contracts.partners import PartnerProduct
from nackshop.contracts.pricing import Listing, PriceStats
from nackshop.partners.fx import RATE_SOURCE, approx_usd
from nackshop.partners.pricing import ConvertedListing, PreparedPartnerListings, converted_note

# Model prose cannot become a new source of monetary/statistical evidence in the main thread.
# Quantities, prices, counts and their paraphrases belong to code (Principle 3); the one digit
# allowance is a model identifier copied from an observed listing title (`_without_title_numbers`).
_NUMBER = re.compile(
    r"\d|[$€£¥%½¼¾⅓⅔⅛²³¹]|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"hundred|thousand|million|half|double|twice|both|all|each|every|several|few|dozens?|"
    r"couple)\b",
    re.I,
)
_FINANCIAL = re.compile(
    r"\b(?:price\w*|cost\w*|cheap\w*|lowest|highest|median|average|mean|minimum|maximum|"
    r"discount\w*|saving\w*|percent\w*|dollars?|euros?|pounds?|yen|free|USD|EUR|GBP|CAD|"
    r"JPY|CNY|INR|converted|conversion|exchange|rate|best\s+deal)\b",
    re.I,
)
FALLBACK_TEXT = "Review the returned merchant listings and their configuration and condition."
# A token is a run of characters between spaces and these separators; its core drops edge
# punctuation and a possessive ("XM5's" -> "XM5"). "/" and ":" stay inside a token, so a title's
# "WH1000XM5/B" or "gid://shop/p/x-1" is one token, and no identifier.
_TOKEN = re.compile(r"[^\s(),;!?\"\[\]{}]+")
_EDGE = ".-'’‘\"“”*_+#&|:/"
# A model identifier: letters and digits, hyphens and dots only between them.
_MODEL = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
# Units: a letter run of these right after digits makes a quantity ("3.5mm", "180ct", "64GB");
# before digits they name a model ("G502", "M2", "V8").
_UNITS = frozenset(
    "mm cm m in ft yd oz lb lbs g kg mg ml l qt gal ct pk pc pcs pack gb tb mb kb mah w kw v hz "
    "khz mhz ghz mp".split()
)
# Letter runs that make any token a price, count or promotion, wherever they sit ("USD199",
# "199bucks", "20percent", "6-count", "Only199", "SAVE20", "x2").
_DENY = frozenset(
    "usd eur gbp cad jpy inr aud dollars dollar bucks cents euro euros pounds percent pct count "
    "ct pack pk only sale off save code promo deal deals now left stock free each coupon bonus "
    "get x".split()
)


def _cores(text: str) -> list[tuple[int, int, str]]:
    """Each token's core: (start, end, case-folded text), in order; empty cores dropped."""
    cores = []
    for match in _TOKEN.finditer(text):
        token = re.sub(r"['’]s$", "", match[0], flags=re.I)
        core = token.lstrip(_EDGE)
        start = match.start() + len(token) - len(core)
        core = core.rstrip(_EDGE)
        if core:
            cores.append((start, start + len(core), core.casefold()))
    return cores


def _identifier(core: str) -> bool:
    """Whether a case-folded core is a model identifier ("wh-1000xm5", "sc-130", "xm5", "g502"):
    letters and digits together, hyphens and dots only between them; no letter run that is a
    price, count or promotion word, nor a unit right after digits; not two all-digit hyphen
    groups (a phone shape, "1-800-flowers"); no "www" or domain ending. Symbols ("$", "%", "@",
    "/", ":") never fit the shape."""
    if _MODEL.fullmatch(core) is None or "www" in core or re.search(r"\.[a-z]{2,}$", core):
        return False
    runs = re.findall(r"[a-z]+|\d+", core)
    letters = [run for run in runs if run.isalpha()]
    if not letters or len(letters) == len(runs):
        return False
    if any(run in _DENY for run in letters):
        return False
    if any(run in _UNITS and prev.isdigit() for prev, run in zip(runs, runs[1:], strict=False)):
        return False
    return sum(group.isdigit() for group in core.split("-")) < 2


def _without_title_numbers(text: str, titles: Iterable[str]) -> str:
    """`text` with each model identifier copied verbatim (case-insensitive) from an observed
    title blanked out, so the number checks see only the digits the model wrote itself. A
    standalone number never passes ("AirPods Pro 2" replaces the text): code-written records
    already show the full titles."""
    sources = {core for title in titles for _, _, core in _cores(title) if _identifier(core)}
    if not sources:
        return text
    for start, end, core in reversed(_cores(text)):
        if core in sources and _identifier(core):
            text = text[:start] + " " + text[end:]
    return text


def qualitative_text(text: str, titles: Iterable[str] = ()) -> str:
    """The model's qualitative draft is optional; all quantitative sections are code-written.

    `titles` are the titles of the products shown to the model in this run: a model identifier
    copied verbatim from one of them may stay (`_without_title_numbers`); any other digit (a
    standalone number included), a number or counting word, a currency sign, a price, cost or
    other money word, a URL or a judge label replaces the text.

    This is a conservative lexical filter, not proof of semantic truth or prompt-injection
    resistance. Model evaluation is still required. Suspicious text is replaced, not repaired
    with another model call, and raw draft text is never signed into the final report.
    """
    lowered = text.lower()
    if (
        not text.strip()
        or len(text) > 1500
        or _NUMBER.search(_without_title_numbers(text, titles))
        or _FINANCIAL.search(text)
        or "http" in lowered
        or "www." in lowered
        or any(label in text for label in ("same_new", "same_used", "not_comparable"))
    ):
        return FALLBACK_TEXT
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
