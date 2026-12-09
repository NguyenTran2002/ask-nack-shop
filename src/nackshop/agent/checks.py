"""Answer checks (ARCHITECTURE.md 2, 7.1 and 7.2): citations, numbers, the partner suggestion.

The model ends its final answer with a `<sources>ID, ID</sources>` block (the singular
`<source>` tag is read as the same block) and, with partners off, may add a
`<suggest_partners>reason</suggest_partners>` tag. `parse_answer` withholds both from the text the
shopper sees. A plain final "Sources:" line (or heading, with the IDs below it) stands in for a
missing block, and is withheld too. Any `<unverified>` tag the model wrote is dropped (only
`finalize` flags a figure). `check_answer` then holds the answer to these rules, in code:

- **Citations:** every cited ID must be citable this turn (the runtime decides what is).
- **Numbers:** every checked figure in the text, and in the suggestion's reason, must exist in this
  turn's evidence (`NumberPool`): the numbers in the text the model read from successful tool
  results, in the shopper's messages, and in verified partner reports carried by the signed
  state, plus the figures of the cart it carries. Money is matched to the cent; percentages and
  other numbers with a decimal point at their written precision. Bare integers are not checked:
  counts, ages, sizes, years and model numbers are almost always copied from records. Product IDs
  and URLs are blanked out on both sides first, so the digits inside an ID can never vouch for a
  price.
- **Approximations (F37):** a partner offer's amount converted into dollars at a reference rate
  is approximate evidence, never exact: the pool keeps it apart (`add_approximate`), and a figure
  only it supports passes only when an approximation word or sign directly precedes it, with
  nothing between but a currency sign or code ("about $33.33", "≈ USD 33.33", "~$33", or the
  report's own `≈USD 33.33`; also "approximately", "approx.", "roughly", "around"). It is
  matched at the figure's written precision ("about $33" for 33.33 passes, "about $34" does
  not). Otherwise it fails like any unverified figure, with its own repair line. A `calculate`
  result over one is approximate too (the tool runtime decides from its inputs).
- **No flat "we don't carry" after a failed search (F44):** when part of the store was left
  unsearched this turn (a search that really ran and failed, with no later success on that
  catalog; the loop says so), an answer that claims the store doesn't carry something is flagged.
- **The Partners button only through the tag:** with partners off, an answer that points the
  shopper at the button ("turn on Partners", "press the Partners button", "try partner search"),
  with no `<suggest_partners>` tag, is flagged: the tag is the only way the suggestion reaches
  the button. A plain statement ("partner search is off") is never flagged, and neither is any
  answer to a shopper message that itself mentions partners.

A failed check, any of the rules above, earns the one repair round (`repair_note`); the last two
rules only ask for a rewrite and change nothing in the text if it still fails. `finalize` then
flags each figure that still fails (F51: the figure stays, wrapped in `<unverified>` tags, so the
web shows it with a warning; `nackshop.contracts.events` says why tags), drops each citation that
still fails, and drops a suggestion whose reason holds one. Each citation kept carries the product
card code built for it from this turn's evidence.

**Limit:** this proves that every checked figure exists in this turn's evidence. It does not prove
which product a figure belongs to: one product's real price said of another passes. The end-to-end
evaluation measures that as price exactness (ARCHITECTURE.md Section 10).
"""

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation
from typing import Literal

from nackshop.contracts.cards import ProductCard
from nackshop.contracts.events import (
    UNVERIFIED_CLOSE,
    UNVERIFIED_OPEN,
    CitationEvent,
    strip_unverified_marks,
)
from nackshop.contracts.products import PRODUCT_ID_PATTERN, Catalog
from nackshop.contracts.tools import SuggestPartners

log = logging.getLogger(__name__)

CitationCatalog = Catalog | Literal["partner"]

ClaimKind = Literal["money", "percent", "decimal"]
ClaimPlace = Literal["text", "reason"]

_REASON_MAX_CHARS = 300

# --- the answer's tags -------------------------------------------------------------------------

_TAG_NAMES = "sources?|suggest_partners"
# A block ends at its closing tag, at the next opening tag (a closing tag left out), or at the end.
_TAG_BLOCK = re.compile(
    rf"<(?P<tag>{_TAG_NAMES})\s*>(?P<body>.*?)(?:</(?P=tag)\s*>|(?=<(?:{_TAG_NAMES})\s*>)|\Z)",
    re.IGNORECASE | re.DOTALL,
)
_STRAY_TAG = re.compile(rf"</?(?:{_TAG_NAMES})\s*>", re.IGNORECASE)
_ID_SEPARATORS = re.compile(r"[\s,]+")

# The plain-text fallback: a "Sources:" label (case-insensitive, optional `#` heading marks and
# `**`/`__` bold; a colon or a heading mark is required) with IDs after it or on the lines below.
_SOURCES_LABEL = re.compile(
    r"^\s*(?P<hash>#{1,6})?\s*(?:\*\*|__)?\s*sources\s*(?:\*\*|__)?\s*(?P<colon>:)?\s*(?:\*\*|__)?"
    r"(?P<rest>.*)$",
    re.IGNORECASE,
)
_ID_NOISE = "*_`()[]<>.;:-•"
_ID_SHAPED = re.compile(rf"{PRODUCT_ID_PATTERN}|.*://\S+|[\w.-]*\d[\w.-]*")


def _line_ids(text: str) -> list[str] | None:
    """The IDs on a line (bullets, bold, backticks and end punctuation dropped), or None when a
    token is not ID-shaped, so a prose line is never read as IDs."""
    tokens = [t.strip(_ID_NOISE) for t in _ID_SEPARATORS.split(text.strip().lstrip("-*•").strip())]
    tokens = [t for t in tokens if t]
    if not all(_ID_SHAPED.fullmatch(t) for t in tokens):
        return None
    return tokens


def _trailing_sources(text: str) -> tuple[str, list[str]] | None:
    """Split a final "Sources:" label line, with any ID lines below it, off the end of `text`:
    (the text before it, the IDs), or None when the answer does not end that way. Blank lines are
    skipped; a label anywhere but the end, or followed by prose, is not a sources line."""
    lines = text.rstrip().split("\n")
    found: list[list[str]] = []
    for i in range(len(lines) - 1, -1, -1):
        line = lines[i]
        if not line.strip():
            continue
        label = _SOURCES_LABEL.match(line)
        if label and (label["colon"] or label["hash"]):
            ids = _line_ids(label["rest"])
            if ids is None:
                return None
            found.append(ids)
            return "\n".join(lines[:i]), [t for ids in reversed(found) for t in ids]
        ids = _line_ids(line)
        if not ids:
            return None
        found.append(ids)
    return None


@dataclass(frozen=True)
class DraftAnswer:
    """The model's final message with its tags withheld. `suggest_reason` is None without a
    `<suggest_partners>` tag, and "" for an empty one. `cited` holds the `<sources>` block's IDs,
    held to the strict citation rule; `loose_cited` holds the IDs read from a plain "Sources:"
    line (only when the block cited nothing): a heuristic parse, so one that is not citable this
    turn is dropped silently, never flagged."""

    text: str
    cited: list[str]
    suggest_reason: str | None
    loose_cited: list[str] = field(default_factory=list)


def parse_answer(raw: str) -> DraftAnswer:
    """Split the model's final message into the shopper's text, the cited IDs (in order, once
    each) and the suggestion's reason (stripped, at most 300 characters). An `<unverified>` tag
    the model wrote is dropped, its figure kept: only `finalize` flags a figure."""
    raw = strip_unverified_marks(raw)
    cited: list[str] = []
    reasons: list[str] = []
    for block in _TAG_BLOCK.finditer(raw):
        if block["tag"].lower() in ("source", "sources"):
            cited.extend(token for token in _ID_SEPARATORS.split(block["body"]) if token)
        else:
            reasons.append(block["body"].strip())
    reason = next((r for r in reasons if r), "" if reasons else None)
    if reason:
        reason = reason[:_REASON_MAX_CHARS].rstrip()
    text = _STRAY_TAG.sub("", _TAG_BLOCK.sub("", raw)).strip()
    loose: list[str] = []
    trailing = _trailing_sources(text)
    if trailing:  # the block wins when it cites anything; the line is withheld either way
        text = trailing[0].strip()
        if not cited:
            loose = trailing[1]
    return DraftAnswer(
        text=text,
        cited=list(dict.fromkeys(cited)),
        suggest_reason=reason,
        loose_cited=list(dict.fromkeys(loose)),
    )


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
    ask about each claim. Approximate values (converted amounts, F37) are kept apart: they never
    support a claim as exact evidence."""

    def __init__(self) -> None:
        self._values: set[Decimal] = set()
        self._rounded: dict[int, frozenset[Decimal]] = {}
        self._approximate: set[Decimal] = set()
        self._approximate_rounded: dict[int, frozenset[Decimal]] = {}

    def copy(self) -> "NumberPool":
        other = NumberPool()
        other._values, other._approximate = set(self._values), set(self._approximate)
        return other

    def add_text(self, text: str) -> None:
        new = evidence_numbers(text) - self._values
        if new:
            self._values |= new
            self._rounded.clear()

    def add_approximate(self, values: Iterable[Decimal]) -> None:
        """Approximate values: each supports only a claim marked as an approximation."""
        new = {abs(value) for value in values if value.is_finite()} - self._approximate
        if new:
            self._approximate |= new
            self._approximate_rounded.clear()

    def supports(self, claim: NumberClaim) -> bool:
        """Money: some pool value equals it to the cent. Anything else: some pool value, rounded
        to the claim's written precision, equals it. Approximate values never count."""
        places = 2 if claim.kind == "money" else claim.decimals
        target = _round(claim.value, places)
        return target is not None and target in _rounded(self._values, self._rounded, places)

    def supports_approximately(self, claim: NumberClaim) -> bool:
        """Some approximate value, rounded to the claim's written precision (money at most to
        the cent), equals it."""
        places = min(claim.decimals, 2) if claim.kind == "money" else claim.decimals
        target = _round(claim.value, places)
        return target is not None and target in _rounded(
            self._approximate, self._approximate_rounded, places
        )

    def is_approximate_only(self, value: Decimal) -> bool:
        """Whether `value`, to the cent, is an approximate value and no exact one (so a
        calculation over it is approximate too)."""
        return self.classify(value) == "approximate"

    def classify(self, value: Decimal) -> Literal["exact", "approximate"] | None:
        """How the pool supports a bare value (a `calculate` input): matched to the cent, or at
        its written precision when it has more places; exact first, then approximate, else None."""
        places = max(2, -value.as_tuple().exponent) if value.is_finite() else 2
        target = _round(abs(value), places)
        if target is None:
            return None
        if target in _rounded(self._values, self._rounded, places):
            return "exact"
        if target in _rounded(self._approximate, self._approximate_rounded, places):
            return "approximate"
        return None


def _rounded(
    values: set[Decimal], cache: dict[int, frozenset[Decimal]], places: int
) -> frozenset[Decimal]:
    if places not in cache:
        rounded = (_round(value, places) for value in values)
        cache[places] = frozenset(r for r in rounded if r is not None)
    return cache[places]


# An approximation word or sign right before a figure, with nothing between but spaces and a
# currency sign or code ("about $33", "approx. US$ 33", "≈USD 33.33", "~$33"). The claim itself
# starts at its own "$" or "USD", so this reads the text that ends where the claim starts.
_MARKED_BEFORE = re.compile(
    r"(?:\b(?:about|approximately|approx\.?|roughly|around)|[~≈])\s*(?:US\$|\$|USD)?\s*$",
    re.IGNORECASE,
)


def marked_approximate(text: str, claim: NumberClaim) -> bool:
    """Whether an approximation word or sign directly precedes `claim` in `text`."""
    return _MARKED_BEFORE.search(text, 0, claim.start) is not None


# --- the two prose rules ------------------------------------------------------------------------

_APOS = "['’]"
_NEGATED = rf"(?:(?:do|does)\s+not|(?:do|does)n{_APOS}t|(?:can|could)n{_APOS}t|cannot)"
# "we don't carry", "we do not currently have", "the store doesn't sell", "not in our catalog",
# "isn't in our catalog", "not something we carry".
_ABSENCE = re.compile(
    rf"\b(?:we|(?:the|our)\s+store)\s+{_NEGATED}\s+(?:(?:currently|presently|actually|really)\s+)?"
    r"(?:carry|sell|stock|have(?!\s+(?:(?:a|an|the|any|more)\s+)?(?:size\s+chart|photos?|pictures?|"
    r"images?|info(?:rmation)?|details?|data|ratings?|reviews?|specs?|specifications?|dimensions|"
    r"measurements?|weight|prices?|way|access|record)))\b"
    r"|\bnot\s+in\s+(?:our|the)\s+(?:catalog|catalogue)\b"
    rf"|\b(?:is|are)(?:\s+not|n{_APOS}t)\s+in\s+(?:our|the)\s+(?:catalog|catalogue)\b"
    r"|\bnot\s+something\s+we\s+(?:carry|sell|stock)\b",
    re.IGNORECASE,
)
# A call to action that points the shopper at the button: "turn on Partners", "switch on partner
# search", "press / click / tap the Partners button", "try partner search". A plain statement
# ("partner search is off", "the Partners button searches other stores") never matches.
_PARTNER_CTA = re.compile(
    r"\b(?:turn|switch)(?:ing)?\s+(?:on|it\s+on)\s+(?:the\s+|our\s+)?partners?\b"
    r"|\b(?:turn|switch)(?:ing)?\s+(?:the\s+)?partners?(?:\s+(?:button|toggle|search))?\s+on\b"
    r"|\b(?:tap|tapping|press|pressing|click|clicking|hit|hitting|enable|enabling|use|using|"
    r"try|trying|select|toggle)\s+(?:on\s+)?(?:(?:the|our|a)\s+)?[\"'“‘]?partners?\b",
    re.IGNORECASE,
)
_PARTNERS_NAMED = re.compile(r"\bpartners?\b", re.IGNORECASE)


def claims_absence(text: str) -> bool:
    """Whether `text` says the store doesn't carry something."""
    return _ABSENCE.search(text) is not None


def points_at_partner_button(text: str) -> bool:
    """Whether `text` tells the shopper to use the Partners button or partner search."""
    return _PARTNER_CTA.search(text) is not None


def names_partners(text: str) -> bool:
    """Whether `text` mentions partners (the shopper asking about them or the button)."""
    return _PARTNERS_NAMED.search(text) is not None


# --- checking, repairing, finalizing -----------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    """`unverified` holds every figure that fails (finalize flags them all); the ones among them
    that only an approximate value supports, with no marker right before them, are also in
    `unmarked_approximate`, for their own repair line. `absence_after_failed_search` and
    `partner_prose_without_tag` are the two prose rules (module docstring): they ask for a
    rewrite and change nothing in the text."""

    unverified: list[NumberClaim]
    bad_citations: list[str]
    unmarked_approximate: list[NumberClaim] = field(default_factory=list)
    absence_after_failed_search: bool = False
    partner_prose_without_tag: bool = False

    @property
    def ok(self) -> bool:
        return (
            not self.unverified
            and not self.bad_citations
            and not self.absence_after_failed_search
            and not self.partner_prose_without_tag
        )


def check_answer(
    draft: DraftAnswer,
    pool: NumberPool,
    citable: Mapping[str, CitationCatalog],
    *,
    search_failed: bool = False,
    partners_suggestable: bool = False,
    shopper_text: str = "",
) -> CheckResult:
    """The figures (in the text, then in the suggestion's reason) the pool does not support, and
    the cited IDs that are not citable this turn. A figure only an approximate value supports
    passes when an approximation word or sign directly precedes it (module docstring).

    `search_failed`: part of the store was left unsearched this turn (a "we don't carry" is then
    flagged). `partners_suggestable`: partners are off and the button can be suggested (a call to
    action with no `<suggest_partners>` tag is then flagged, unless `shopper_text`, the shopper's
    latest message, itself mentions partners). Both flags default to off."""
    claims = number_claims(draft.text)
    if draft.suggest_reason:
        claims += number_claims(draft.suggest_reason, where="reason")
    unverified: list[NumberClaim] = []
    unmarked: list[NumberClaim] = []
    for claim in claims:
        if pool.supports(claim):
            continue
        if pool.supports_approximately(claim):
            text = draft.text if claim.where == "text" else draft.suggest_reason or ""
            if marked_approximate(text, claim):
                continue
            unmarked.append(claim)
        unverified.append(claim)
    return CheckResult(
        unverified=unverified,
        bad_citations=[product_id for product_id in draft.cited if product_id not in citable],
        unmarked_approximate=unmarked,
        absence_after_failed_search=search_failed and claims_absence(draft.text),
        partner_prose_without_tag=(
            partners_suggestable
            and draft.suggest_reason is None
            and not names_partners(shopper_text)
            and points_at_partner_button(draft.text)
        ),
    )


def _figures(claims: Iterable[NumberClaim]) -> str:
    return ", ".join(
        dict.fromkeys(
            claim.raw if claim.where == "text" else f"{claim.raw} (in <suggest_partners>)"
            for claim in claims
        )
    )


def repair_note(result: CheckResult) -> str:
    """The message that sends a failed answer back to the model for its one rewrite ("" when the
    answer passed)."""
    if result.ok:
        return ""
    lines = ["Your answer did not pass the store's checks, so the shopper has not seen it."]
    approximate = {id(claim) for claim in result.unmarked_approximate}
    others = [claim for claim in result.unverified if id(claim) not in approximate]
    if others:
        lines.append(
            "- These figures match no number in this turn's tool results or the shopper's "
            f"messages: {_figures(others)}. Use only numbers from those. Compute anything else "
            "(totals, differences, discounts, percentages, unit conversions) with `calculate` or "
            "`convert_units`, over numbers from those only, and quote its result. Leave out a "
            "figure you cannot find or compute."
        )
    if result.unmarked_approximate:
        lines.append(
            "- These figures are approximate (a currency conversion marked ≈ in a partner report, "
            f"or calculated from one): {_figures(result.unmarked_approximate)}. Give each one only "
            'after the merchant\'s own price, with "about" directly before the figure (as in '
            '"€30.00, about $33.33"), or leave it out.'
        )
    if result.bad_citations:
        lines.append(
            "- These cited IDs did not come from this turn's tool results: "
            f"{', '.join(result.bad_citations)}. Fetch a product with `get_products` before "
            "citing it, or leave it out of <sources>."
        )
    if result.absence_after_failed_search:
        lines.append(
            "- Your answer says the store doesn't carry something, but a search this turn "
            'returned an error, so part of the store was not searched. Do not say a flat "we '
            'don\'t carry" (or "we don\'t have", "not in our catalog"): say that part of '
            "the store couldn't be searched just now, and give what the searches that did run "
            "found."
        )
    if result.partner_prose_without_tag:
        lines.append(
            "- Your answer tells the shopper to use the Partners button or partner search, with no "
            "<suggest_partners> tag. The tag is the only way the suggestion reaches the button: "
            "put the suggestion in a <suggest_partners> tag, and take the instruction out of the "
            "text."
        )
    lines.append("Then write the whole answer again, in the same format.")
    return "\n".join(lines)


@dataclass(frozen=True)
class FinalAnswer:
    """What the shopper gets. `flagged` holds the figures wrapped in `UNVERIFIED_OPEN` and
    `UNVERIFIED_CLOSE` (as written, in text order); `dropped` holds the cited IDs left out."""

    text: str
    citations: list[CitationEvent]
    suggest: SuggestPartners | None
    flagged: list[str]
    dropped: list[str]


def _flag_start(text: str, start: int) -> int:
    """Where a figure's opening tag goes: before any backslashes right before the figure, since a
    Markdown escape (`\\$34.00`) would otherwise escape the tag's `<` and show it as text."""
    while start > 0 and text[start - 1] == "\\":
        start -= 1
    return start


def finalize(
    draft: DraftAnswer,
    result: CheckResult,
    citable: Mapping[str, CitationCatalog],
    *,
    partners_on: bool,
    cards: Mapping[str, ProductCard],
) -> FinalAnswer:
    """Apply `result` (from `check_answer` on this `draft`): flag each unverified figure in the
    text (kept, wrapped in the unverified tags), keep the citable IDs in order, each with its card
    from `cards`, and keep the suggestion
    only while partners are off and its reason is non-empty and fully verified (a suggestion with
    an unchecked figure is dropped, not masked). A citable ID without a card is dropped with a
    warning (every citable ID has one, so it never should be)."""
    text = draft.text
    flagged: list[str] = []
    in_text = [claim for claim in result.unverified if claim.where == "text"]
    for claim in sorted(in_text, key=lambda c: c.start, reverse=True):
        if text[claim.start : claim.end] != claim.raw:
            raise ValueError(f"the claim {claim.raw!r} is not in this draft's text")
        start = _flag_start(text, claim.start)
        text = (
            text[:start]
            + UNVERIFIED_OPEN
            + text[start : claim.end]
            + UNVERIFIED_CLOSE
            + text[claim.end :]
        )
        flagged.append(claim.raw)
    flagged.reverse()
    reason_ok = not any(claim.where == "reason" for claim in result.unverified)
    suggest = (
        SuggestPartners(reason=draft.suggest_reason)
        if not partners_on and draft.suggest_reason and reason_ok
        else None
    )
    citations: list[CitationEvent] = []
    dropped: list[str] = []
    for product_id in [*draft.cited, *(i for i in draft.loose_cited if i in citable)]:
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
        flagged=flagged,
        dropped=dropped,
    )
