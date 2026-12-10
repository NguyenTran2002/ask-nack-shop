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
# Prices, amounts, statistics and exact counts belong to code (Principle 3); the digit allowances
# are a model identifier, a title phrase or an age mark copied from an observed listing title
# (`_without_title_numbers`).
# F92 (the lead, December 10: refuse only what protects the shopper). Refused: a digit or a
# numeric sign (currency, percent, fraction, superscript, circled or Roman numeral), an exact
# number word from "two" up (and "zero", "dozen", "hundred" to "trillion", "half", "twice", a
# number word glued to a count, "twopack", "twofold"), and "double" outside the innocent
# compounds below ("double-pack" stays refused). Lifted, as they state no exact number: "one",
# "both", "all", "each", "every", "several", "few", "couple", "dozens".
_DOUBLE_OK = "checks?|checked|checking|wall|walled|sided|layer|layered|insulated|stitched"
_NUMBER = re.compile(
    r"\d|[$€£¥¢₹₩₽₺₱₪₫฿₦₴₡₲₵₸₼₾%½¼¾⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞⁰¹²³⁴⁵⁶⁷⁸⁹①-⑳Ⅰ-ↈ]|"
    r"\b(?:zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
    r"eighty|ninety|hundred|thousand|million|billion|trillion|dozen)(?:fold|packs?|pk|count|"
    r"sets?)?\b|\b(?:half|twice)\b|"
    rf"\bdouble(?![- ](?:{_DOUBLE_OK})\b)",
    re.I,
)
# Money units and slang, refused like the currency codes: with "one" and "few" lifted, "one cent
# more" or "a few bucks less" would otherwise pass (review I1).
_MONEY_UNITS = (
    "dollars?|bucks?|cents?|pence|penn(?:y|ies)|quid|fivers?|tenners?|euros?|pounds?|yen|yuan|"
    "renminbi|rupees?|pesos?|reais|francs?|kron(?:a|or|e|er)|rubles?|roubles?|liras?|lire|"
    "shekels?|baht|ringgit|dirhams?|rand"
)
# F92: price, cost and cheap words, money units and statistic words, currencies and conversions
# stay refused. Lifted as ordinary words: "mean" (the verb), "rate" ("flow rate"; "exchange"
# still catches "exchange rate"), and "free" or "saving" in a compound ("BPA-free",
# "space-saving"); "cost" no longer matches "costume".
_FINANCIAL = re.compile(
    r"\b(?:price\w*|cost(?:s|ly|lier|liest|ing|ed)?|cheap\w*|lowest|highest|median|average|"
    rf"minimum|maximum|discount\w*|(?<!-)saving\w*|percent\w*|{_MONEY_UNITS}|"
    r"(?<!-)free|USD|EUR|GBP|CAD|JPY|CNY|INR|AUD|MXN|BRL|CHF|converted|conversion|exchange|"
    r"best\s+deal)\b",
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
# F88, title phrases: a whole number right after a word, only spaces between ("Level 2", "Stage
# 3", "Pro 2"). The word starts a word (never after an apostrophe: "Brown's 3"), and the number
# stands alone: no letter, digit, "%" or currency sign right after it, and no ".", ",", "/", ":"
# or "-" joining it to more ("2.5", "1,299", "2/3", "2-pack"). A "+" may follow ("Ages 8+").
_PHRASE = re.compile(r"(?<![\w'’])([a-z]{2,})( +)(\d+)(?![\w%$€£¥]|[.,/:-]\w)", re.I)
# Words that make the number after them an amount, a count, a price, a promotion or a rank, so
# they never start a title phrase ("Pack of 3", "Only 3", "Sale 199", "for 199", "Top 10"). A
# number word before it is refused anyway, by `_NUMBER`.
_PHRASE_DENY = _DENY | frozenset(
    "packs pcs pc piece pieces set sets pair pairs bundle bundles box boxes case cases lot lots "
    "qty quantity unit units total of for at to by and or with from under over per than about "
    "around approx approximately roughly nearly almost up just least most max min plus minus "
    "times buy in on into within after before between vs versus top was were msrp rrp retail "
    "reg regular list below above value worth".split()
)
# A word right after a title phrase's number that makes it a quantity, a count, an amount or an
# age in the model's own words ("Level 2 pack", "Size 4 oz", "Stage 3 months", "Prime 399
# dollars"): the phrase is refused.
_AFTER_PHRASE = (
    _DENY
    | _UNITS
    | frozenset(
        "packs pcs pc piece pieces set sets pair pairs units unit bottles items count counts "
        "months month mos mo weeks week years year yrs yr days day hours hour".split()
    )
    # Who carries it reads as a count ("the bottle 8 merchants carry", review M2); "listings",
    # "models" or "offers" describe the labelled product ("the Level 2 listings") and pass.
    | frozenset(
        "merchants merchant sellers seller stores store shops shop retailers vendors".split()
    )
    | frozenset(
        "dollar dollars buck bucks cent cents pence penny pennies quid euro euros pound pounds yen "
        "yuan rupee rupees peso pesos reais franc francs krona kronor krone kroner ruble rubles "
        "lira lire".split()
    )
)
# The word after the number, past spaces and a "+" ("Stage 3+ months", review M1).
_NEXT_WORD = re.compile(r"[\s+]*([a-z]+)", re.I)
# F88, age marks: digits glued to "m" (months) or "y" (years) and a "+" ("0m+", "3m+", "6M+"),
# the stage marks of baby products. The "+" keeps "3m" (metres) a measurement.
_AGE_MARK = re.compile(r"(?<![\w.-])\d{1,2}[my]\+(?!\w)", re.I)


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


def _phrases(text: str) -> list[tuple[int, int, tuple[str, str]]]:
    """Each title phrase in `text` (`_PHRASE`) whose word may start one: the number's (start,
    end) and the (case-folded word, number) pair."""
    return [
        (match.start(3), match.end(3), (match[1].casefold(), match[3]))
        for match in _PHRASE.finditer(text)
        if match[1].casefold() not in _PHRASE_DENY
    ]


def _without_title_numbers(text: str, titles: Iterable[str]) -> str:
    """`text` with the digits copied verbatim (case-insensitive) from an observed title blanked
    out, so the number checks see only the digits the model wrote itself. Three kinds qualify:
    a model identifier (F49: "WH-1000XM5", "G502"); a title phrase (F88: "Level 2", "Pro 2"),
    the same word and number with only spaces between in the title and in the text, unless a
    quantity, count or age word follows the number in the text ("Level 2 pack", "Stage 3
    months"); and an age mark (F88: "3m+", "6M+"). Any other number is standalone and stays in,
    so it replaces the text: code-written records already show the full titles."""
    titles = list(titles)
    sources = {core for title in titles for _, _, core in _cores(title) if _identifier(core)}
    pairs = {pair for title in titles for _, _, pair in _phrases(title)}
    marks = {m[0].casefold() for title in titles for m in _AGE_MARK.finditer(title)}
    spans = [(s, e) for s, e, core in _cores(text) if core in sources and _identifier(core)]
    for start, end, pair in _phrases(text):
        after = _NEXT_WORD.match(text, end)
        if pair in pairs and not (after and after[1].casefold() in _AFTER_PHRASE):
            spans.append((start, end))
    spans.extend(m.span() for m in _AGE_MARK.finditer(text) if m[0].casefold() in marks)
    # Each span becomes spaces of its own length, so positions in the result match `text`
    # (`refused_words` reads both); overlapping spans ("3y" and "3y+") are fine.
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


_JUDGE_LABELS = ("same_new", "same_used", "not_comparable")
_WORD_EDGE = ".,;:!?()[]{}\"'“”‘’*_"


def refused_words(text: str, titles: Iterable[str] = ()) -> list[str]:
    """The words that make `qualitative_text` replace `text`, as written there, in order, each
    once (case ignored): a token holding a digit or numeric sign that no title allowance covers,
    an exact number word, a price or money word, a URL, a judge label. Empty when the filter
    keeps the text, and when it is empty or too long, which no rewrite of words fixes (the text
    repair, F91, names these words back to the model)."""
    if not text.strip() or len(text) > 1500:
        return []
    titles = list(titles)
    blanked = _without_title_numbers(text, titles)  # same length and positions as `text`
    found: list[tuple[int, str]] = []
    for match in _NUMBER.finditer(blanked):
        if match[0].isalpha():
            found.append((match.start(), match[0]))
            continue
        # The whole token around a digit or sign: blanking keeps the other tokens verbatim.
        start = blanked.rfind(" ", 0, match.start()) + 1
        end = len(blanked) if (cut := blanked.find(" ", match.end())) < 0 else cut
        token = blanked[start:end].strip(_WORD_EDGE)
        found.append((start, token or match[0]))
    # Money words, URLs and labels on the raw text, as `qualitative_text` checks them, so a money
    # word inside a copied identifier ("Price2Go") is named too (review M6).
    found += [(match.start(), match[0]) for match in _FINANCIAL.finditer(text)]
    found += [
        (match.start(), match[0].strip(_WORD_EDGE))
        for match in re.finditer(r"\S*(?:http|www\.)\S*", text, re.I)
    ]
    found += [(text.find(label), label) for label in _JUDGE_LABELS if label in text]
    words, seen = [], set()
    for _, word in sorted(found):
        if word.casefold() not in seen:
            seen.add(word.casefold())
            words.append(word)
    return words


def qualitative_text(text: str, titles: Iterable[str] = ()) -> str:
    """The model's qualitative draft is optional; all quantitative sections are code-written.

    `titles` are the titles of the products shown to the model in this run: a model identifier,
    a title phrase ("Level 2") or an age mark ("3m+") copied verbatim from one of them may stay
    (`_without_title_numbers`); any other digit (a standalone number included) or numeric sign,
    an exact number word from "two" up, a price, cost, cheap, money or statistic word, a URL or
    a judge label replaces the text (F92: vague quantifiers such as "several" pass).

    This is a conservative lexical filter, not proof of semantic truth or prompt-injection
    resistance. Model evaluation is still required. Suspicious text is replaced here, never
    repaired; the subagent may ask the model once for a rewrite (F91), which passes this filter
    again. Raw draft text is never signed into the final report.
    """
    lowered = text.lower()
    if (
        not text.strip()
        or len(text) > 1500
        or _NUMBER.search(_without_title_numbers(text, titles))
        or _FINANCIAL.search(text)
        or "http" in lowered
        or "www." in lowered
        or any(label in text for label in _JUDGE_LABELS)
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
