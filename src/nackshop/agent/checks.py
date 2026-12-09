"""Answer checks (ARCHITECTURE.md 2, 7.1 and 7.2): citations, numbers, the partner suggestion.

The model ends its final answer with a `<sources>ID, ID</sources>` block and, with partners off,
may add a `<suggest_partners>reason</suggest_partners>` tag. `parse_answer` withholds both from the
text the shopper sees. `check_answer` then holds the answer to two rules, in code:

- **Citations:** every cited ID must be citable this turn (the runtime decides what is).
- **Numbers:** every checked figure in the text, and in the suggestion's reason, must exist in this
  turn's evidence (`NumberPool`): the numbers in the text the model read from successful tool
  results, in the shopper's messages, and in verified partner reports carried by the signed
  state, plus the figures of the cart it carries. Money is matched to the cent; percentages and
  other numbers with a decimal point at their written precision. Bare integers are not checked:
  counts, ages, sizes, years and model numbers are almost always copied from records. Product IDs
  and URLs are blanked out on both sides first, so the digits inside an ID can never vouch for a
  price.

A failed check earns one repair round (`repair_note`); `finalize` then masks each figure that still
fails, drops each citation that still fails, and drops a suggestion whose reason holds one. Each
citation kept carries the product card code built for it from this turn's evidence.

**Limit:** this proves that every checked figure exists in this turn's evidence. It does not prove
which product a figure belongs to: one product's real price said of another passes. The end-to-end
evaluation measures that as price exactness (ARCHITECTURE.md Section 10).
"""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation
from typing import Literal

from nackshop.contracts.cards import ProductCard
from nackshop.contracts.events import CitationEvent
from nackshop.contracts.products import PRODUCT_ID_PATTERN, Catalog
from nackshop.contracts.tools import SuggestPartners

log = logging.getLogger(__name__)

UNVERIFIED_MARK = "[number not verified]"

CitationCatalog = Catalog | Literal["partner"]

ClaimKind = Literal["money", "percent", "decimal"]
ClaimPlace = Literal["text", "reason"]

_REASON_MAX_CHARS = 300

# --- the answer's tags -------------------------------------------------------------------------

_TAG_NAMES = "sources|suggest_partners"
# A block ends at its closing tag, at the next opening tag (a closing tag left out), or at the end.
_TAG_BLOCK = re.compile(
    rf"<(?P<tag>{_TAG_NAMES})\s*>(?P<body>.*?)(?:</(?P=tag)\s*>|(?=<(?:{_TAG_NAMES})\s*>)|\Z)",
    re.IGNORECASE | re.DOTALL,
)
_STRAY_TAG = re.compile(rf"</?(?:{_TAG_NAMES})\s*>", re.IGNORECASE)
_ID_SEPARATORS = re.compile(r"[\s,]+")


@dataclass(frozen=True)
class DraftAnswer:
    """The model's final message with its tags withheld. `suggest_reason` is None without a
    `<suggest_partners>` tag, and "" for an empty one."""

    text: str
    cited: list[str]
    suggest_reason: str | None


def parse_answer(raw: str) -> DraftAnswer:
    """Split the model's final message into the shopper's text, the cited IDs (in order, once
    each) and the suggestion's reason (stripped, at most 300 characters)."""
    cited: list[str] = []
    reasons: list[str] = []
    for block in _TAG_BLOCK.finditer(raw):
        if block["tag"].lower() == "sources":
            cited.extend(token for token in _ID_SEPARATORS.split(block["body"]) if token)
        else:
            reasons.append(block["body"].strip())
    reason = next((r for r in reasons if r), "" if reasons else None)
    if reason:
        reason = reason[:_REASON_MAX_CHARS].rstrip()
    text = _STRAY_TAG.sub("", _TAG_BLOCK.sub("", raw)).strip()
    return DraftAnswer(text=text, cited=list(dict.fromkeys(cited)), suggest_reason=reason)


# --- numbers -----------------------------------------------------------------------------------

_ID_BODY = PRODUCT_ID_PATTERN.removeprefix("^").removesuffix("$")
_ID_TOKEN = rf"(?<![A-Za-z0-9]){_ID_BODY}(?![A-Za-z0-9])"
# A URL of any scheme (so `gid://` partner IDs too). It starts only at the start of a word, which
# keeps the scan linear on long runs of word characters.
_URL_START = r"(?<!\w)\w+://"
# Blanked before numbers are read: URLs, stopping at quotes so compact JSON keeps the next field,
# and product-ID tokens.
_NOT_EVIDENCE = re.compile(rf"{_URL_START}[^\s\"'<>]+|{_ID_TOKEN}")
# Blanked before claims are found: the same, but a URL in the answer also stops at ) ] , and $,
# so a figure glued to a link ("[link](https://x.com/p/1)—$5.99") is still checked.
_NOT_A_CLAIM = re.compile(rf"{_URL_START}[^\s\"'<>()\[\],$]+|{_ID_TOKEN}")

# Evidence: every number, signs dropped (so negatives enter as absolute values), JSON exponents
# read. A number with thousands separators ("1,299.99") is read whole, never piece by piece; one
# right after "[" or "," is a compact JSON list ("[100,250]"), read piece by piece.
_EVIDENCE_NUMBER = re.compile(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+")
_GROUPED_NUMBER = re.compile(r"(?<![\d.,\[])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)")

# Claims: an optional money prefix, a number, an optional money, cents or percent suffix (after a
# space or a hyphen: "a 40-dollar card"). A number never starts inside a word or a dotted run, and
# never stops before another ".digit", so model and version numbers (v2.5, 1.2.3) and dates
# (12.08.2026) are not figures.
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+"
_CLAIM = re.compile(
    r"(?:(?P<prefix>(?:US)?\$\s?|(?<![\w$])USD\s?)|(?<![\w.$]))"
    rf"(?P<number>{_NUMBER})(?!\.?\d)"
    r"(?P<suffix>[\s-]?(?:%|¢|(?i:percent|per\s?cent|usd|dollars?|bucks|cents?)\b))?"
)
# Between the two ends of a range ("$5–12", "$5—12", "10-15%", "$5 to 9"): the unit of one end
# carries to the other.
_RANGE_GAP = re.compile(r"\s*[-–—]\s*|\s+to\s+")

# A claim's unit: cents are money, read as dollars (calculate returns dollars).
_Unit = Literal["money", "cents", "percent"]

# All rounding: half up, with room for any price; a number too large to round is never matched.
_ROUNDING = Context(prec=50, rounding=ROUND_HALF_UP, traps=[InvalidOperation])


@dataclass(frozen=True)
class NumberClaim:
    """A figure the answer states. `start`/`end` index into the string named by `where` (the
    answer text or the suggestion's reason); `decimals` is its written precision."""

    raw: str
    value: Decimal
    kind: ClaimKind
    decimals: int
    start: int
    end: int
    where: ClaimPlace = "text"


def _blank(text: str, pattern: re.Pattern[str]) -> str:
    """The text with `pattern`'s matches (URLs, product-ID tokens) replaced by spaces, so indices
    are kept."""
    return pattern.sub(lambda m: " " * len(m.group()), text)


def _round(value: Decimal, places: int) -> Decimal | None:
    try:
        return value.quantize(Decimal(1).scaleb(-places), context=_ROUNDING)
    except InvalidOperation:
        return None


def _unit(match: re.Match[str]) -> _Unit | None:
    if match["prefix"]:
        return "money"
    suffix = (match["suffix"] or "").strip().removeprefix("-").lower()
    if not suffix:
        return None
    if suffix == "%" or suffix.startswith("per"):
        return "percent"
    return "cents" if suffix == "¢" or suffix.startswith("cent") else "money"


def number_claims(text: str, *, where: ClaimPlace = "text") -> list[NumberClaim]:
    """The figures in `text` that are checked: money (both ends of a range; cents read as
    dollars), percentages, and other numbers with a decimal point. Bare integers, IDs and URLs are
    left out."""
    matches = list(_CLAIM.finditer(_blank(text, _NOT_A_CLAIM)))
    units: list[_Unit | None] = []
    for i, match in enumerate(matches):
        unit = _unit(match)
        if i and _RANGE_GAP.fullmatch(text, matches[i - 1].end(), match.start()):
            if unit is None:
                unit = units[-1]
            elif units[-1] is None:
                units[-1] = unit
        units.append(unit)
    claims: list[NumberClaim] = []
    for match, unit in zip(matches, units, strict=True):
        number = match["number"]
        digits = number.replace(",", "")
        decimals = len(number.partition(".")[2])
        kind: ClaimKind
        if unit == "cents":
            kind, value, decimals = "money", Decimal(f"{digits}E-2"), decimals + 2
        elif unit is None:
            if not decimals:
                continue  # a bare integer
            kind, value = "decimal", Decimal(digits)
        else:
            kind, value = unit, Decimal(digits)
        claims.append(
            NumberClaim(
                raw=text[match.start() : match.end()],
                value=value,
                kind=kind,
                decimals=decimals,
                start=match.start(),
                end=match.end(),
                where=where,
            )
        )
    return claims


def _evidence_value(written: str) -> Decimal | None:
    """`written` as a Decimal, or None when it can't be built (an exponent out of range)."""
    try:
        return Decimal(written.replace(",", ""))
    except InvalidOperation:
        return None


def evidence_numbers(text: str) -> set[Decimal]:
    """Every number in `text` as an absolute value, after URLs and product-ID tokens are
    removed. A number that can't be built (such as `1e9999999999999999999`, which untrusted text
    may hold) is skipped."""
    clean = _blank(text, _NOT_EVIDENCE)
    written = [m.group() for m in _GROUPED_NUMBER.finditer(clean)]
    written += [m.group() for m in _EVIDENCE_NUMBER.finditer(_GROUPED_NUMBER.sub(" ", clean))]
    return {value for w in written if (value := _evidence_value(w)) is not None}


class NumberPool:
    """This turn's evidence: feed it every text the figures may come from (successful tool
    results, the shopper's messages, verified partner reports, the signed cart's figures), then
    ask about each claim."""

    def __init__(self) -> None:
        self._values: set[Decimal] = set()
        self._rounded: dict[int, frozenset[Decimal]] = {}

    def add_text(self, text: str) -> None:
        new = evidence_numbers(text) - self._values
        if new:
            self._values |= new
            self._rounded.clear()

    def supports(self, claim: NumberClaim) -> bool:
        """Money: some pool value equals it to the cent. Anything else: some pool value, rounded
        to the claim's written precision, equals it."""
        places = 2 if claim.kind == "money" else claim.decimals
        target = _round(claim.value, places)
        return target is not None and target in self._rounded_to(places)

    def _rounded_to(self, places: int) -> frozenset[Decimal]:
        if places not in self._rounded:
            rounded = (_round(value, places) for value in self._values)
            self._rounded[places] = frozenset(r for r in rounded if r is not None)
        return self._rounded[places]


# --- checking, repairing, finalizing -----------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    unverified: list[NumberClaim]
    bad_citations: list[str]

    @property
    def ok(self) -> bool:
        return not self.unverified and not self.bad_citations


def check_answer(
    draft: DraftAnswer, pool: NumberPool, citable: Mapping[str, CitationCatalog]
) -> CheckResult:
    """The figures (in the text, then in the suggestion's reason) the pool does not support, and
    the cited IDs that are not citable this turn."""
    claims = number_claims(draft.text)
    if draft.suggest_reason:
        claims += number_claims(draft.suggest_reason, where="reason")
    return CheckResult(
        unverified=[claim for claim in claims if not pool.supports(claim)],
        bad_citations=[product_id for product_id in draft.cited if product_id not in citable],
    )


def repair_note(result: CheckResult) -> str:
    """The message that sends a failed answer back to the model for its one rewrite ("" when the
    answer passed)."""
    if result.ok:
        return ""
    lines = ["Your answer did not pass the store's checks, so the shopper has not seen it."]
    if result.unverified:
        figures = ", ".join(
            dict.fromkeys(
                claim.raw if claim.where == "text" else f"{claim.raw} (in <suggest_partners>)"
                for claim in result.unverified
            )
        )
        lines.append(
            "- These figures match no number in this turn's tool results or the shopper's "
            f"messages: {figures}. Use only numbers from those. Compute anything else (totals, "
            "differences, discounts, percentages, unit conversions) with `calculate` or "
            "`convert_units` and quote its result. Leave out a figure you cannot find or compute."
        )
    if result.bad_citations:
        lines.append(
            "- These cited IDs did not come from this turn's tool results: "
            f"{', '.join(result.bad_citations)}. Fetch a product with `get_products` before "
            "citing it, or leave it out of <sources>."
        )
    lines.append("Then write the whole answer again, in the same format.")
    return "\n".join(lines)


@dataclass(frozen=True)
class FinalAnswer:
    """What the shopper gets. `masked` holds the figures replaced by `UNVERIFIED_MARK` (in text
    order); `dropped` holds the cited IDs left out."""

    text: str
    citations: list[CitationEvent]
    suggest: SuggestPartners | None
    masked: list[str]
    dropped: list[str]


def finalize(
    draft: DraftAnswer,
    result: CheckResult,
    citable: Mapping[str, CitationCatalog],
    *,
    partners_on: bool,
    cards: Mapping[str, ProductCard],
) -> FinalAnswer:
    """Apply `result` (from `check_answer` on this `draft`): mask each unverified figure in the
    text, keep the citable IDs in order, each with its card from `cards`, and keep the suggestion
    only while partners are off and its reason is non-empty and fully verified (a suggestion with
    an unchecked figure is dropped, not masked). A citable ID without a card is dropped with a
    warning (every citable ID has one, so it never should be)."""
    text = draft.text
    masked: list[str] = []
    in_text = [claim for claim in result.unverified if claim.where == "text"]
    for claim in sorted(in_text, key=lambda c: c.start, reverse=True):
        if text[claim.start : claim.end] != claim.raw:
            raise ValueError(f"the claim {claim.raw!r} is not in this draft's text")
        text = text[: claim.start] + UNVERIFIED_MARK + text[claim.end :]
        masked.append(claim.raw)
    masked.reverse()
    reason_ok = not any(claim.where == "reason" for claim in result.unverified)
    suggest = (
        SuggestPartners(reason=draft.suggest_reason)
        if not partners_on and draft.suggest_reason and reason_ok
        else None
    )
    citations: list[CitationEvent] = []
    dropped: list[str] = []
    for product_id in draft.cited:
        if product_id in citable and product_id in cards:
            citations.append(
                CitationEvent(
                    product_id=product_id, catalog=citable[product_id], card=cards[product_id]
                )
            )
            continue
        if product_id in citable:
            log.warning("citable product %s has no card: its citation is dropped", product_id)
        dropped.append(product_id)
    return FinalAnswer(
        text=text,
        citations=citations,
        suggest=suggest,
        masked=masked,
        dropped=dropped,
    )
