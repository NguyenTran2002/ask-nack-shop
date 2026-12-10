"""Answer checks (ARCHITECTURE.md 2, 7.1 and 7.2): citations, numbers, the partner suggestion.

The model ends its final answer with a `<sources>ID, ID</sources>` block (the singular
`<source>` tag is read as the same block) and, with partners off, may add a
`<suggest_partners>reason</suggest_partners>` tag. `parse_answer` withholds both from the text the
shopper sees. A plain final "Sources:" line (or heading, with the IDs below it) stands in for a
missing block, and is withheld too, also when it mixes names with product IDs (only its IDs are
read), so the shopper never sees internal IDs. Any `<unverified>` tag the model wrote is dropped
(only `finalize` flags a figure). `check_answer` then holds the answer to these rules, in code:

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
- **An answer that names products cites them:** an answer that cites none of this turn's citable
  IDs but names products this turn's results showed (a title, or one of their prices;
  `named_products`), other than the cart's, is flagged, so the shopper isn't left with products
  and no cards. An answer ending with an empty `<sources></sources>` (none on purpose) is not.
- **Words are not checked against photos:** the model also sees the store products' listing photos
  (`nackshop.agent.photos`), and may state what one plainly shows (taller, red, round). Such a
  trait is words, which no check reads, so it passes as it is; a figure is never evidence from a
  photo: the photos add nothing to the pool, so a size or price read off a photo must still match
  a listing's text or a tool result.

A failed check, any of the rules above, earns the one repair round (`repair_note`); the two prose
rules and the citing rule only ask for a rewrite, and change nothing in the text if it still
fails. `finalize` then flags each figure that still fails (F51: the figure stays, wrapped in
`<unverified>` tags, so the web shows it with a warning; `nackshop.contracts.events` says why
tags), drops each citation that still fails, and drops a suggestion whose reason holds one. An
answer still citing nothing gets a citation, from code, for each product it names clearly outside
a part that rules something out (precision first: never one it may not name or rules out), unless
it ends with an empty `<sources></sources>`, the model's way of citing nothing on purpose. Each
citation carries the product card code built for it from this turn's evidence.

**Limit:** this proves that every checked figure exists in this turn's evidence. It does not prove
which product a figure belongs to: one product's real price said of another passes. The end-to-end
evaluation measures that as price exactness (ARCHITECTURE.md Section 10).
"""

import logging
import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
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
    skipped; a label anywhere but the end, or followed by prose, is not a sources line. A label
    line with a colon whose rest mixes names with product IDs ("Sources: Dr. Brown's Level 2
    nipples (B0C66LKVB9), …") is a sources line too, read for its product IDs: the shopper never
    sees internal IDs. A label line with no product ID in it stays prose."""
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
                named = re.findall(_ID_TOKEN, label["rest"]) if label["colon"] else []
                if not named:
                    return None
                ids = named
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
    turn is dropped silently, never flagged. `sources_block` says whether a `<sources>` block was
    there at all: an empty one (`<sources></sources>`) is the model saying it cites nothing on
    purpose, so code then cites nothing for it (`finalize`)."""

    text: str
    cited: list[str]
    suggest_reason: str | None
    loose_cited: list[str] = field(default_factory=list)
    sources_block: bool = False


# Written inside a sources block, this is no ID: the block says "none".
_NO_ID = frozenset({"none"})


def parse_answer(raw: str) -> DraftAnswer:
    """Split the model's final message into the shopper's text, the cited IDs (in order, once
    each) and the suggestion's reason (stripped, at most 300 characters). An `<unverified>` tag
    the model wrote is dropped, its figure kept: only `finalize` flags a figure. A "none" written
    in the sources block is read as no ID (the block is then empty)."""
    raw = strip_unverified_marks(raw)
    cited: list[str] = []
    reasons: list[str] = []
    block_seen = False
    for block in _TAG_BLOCK.finditer(raw):
        if block["tag"].lower() in ("source", "sources"):
            block_seen = True
            cited.extend(
                token
                for token in _ID_SEPARATORS.split(block["body"])
                if token and token.strip(_ID_NOISE).casefold() not in _NO_ID
            )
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
        sources_block=block_seen,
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


# --- products the answer names -----------------------------------------------------------------

# A word: a run of letters and digits, in any script ("Pokémon" is one word).
_NAME_WORD = re.compile(r"[^\W_]+")
# Words that never identify a product on their own.
_NAME_STOPWORDS = frozenset(
    "a an and as at by for from in is it its of on or the to with new set pack kit".split()
)
# A model code: a letter right before a digit, in a word of three characters or more ("HY1200",
# "7AM2M", "PS5"). A quantity puts its digits first ("100ml", "4k", "2pcs") and is not one.
_MODEL_CODE = re.compile(r"[^\W\d_]\d")
# A unit of the answer: one sentence, or one line (a bullet). A period after a common
# abbreviation ("Dr. Brown's", "approx. $5") ends no sentence.
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")
_ABBREVIATION = re.compile(
    r"(?:^|[\s(])(?:dr|mr|mrs|ms|st|vs|etc|e\.g|i\.e|approx|inc|co|jr|sr|ft|oz|lb|lbs)\.$",
    re.IGNORECASE,
)
# Words that rule a product out rather than offer it ("I'd skip the Level 4", "too big a leap",
# "they fit only wide-neck bottles", "more than he needs", "over your budget", "meant for older
# babies", "for wide-neck bottles only"). A heuristic: it only keeps code from citing a product,
# so it errs toward finding a rule-out.
_RULE_OUT = re.compile(
    r"\b(?:skip|skipping|avoid|steer\s+clear|pass\s+on|hold\s+off|caution|careful|beware|wrong|unless"
    r"|incompatible|instead\s+of|rather\s+than|later\s+on|down\s+the\s+road)\b"
    r"|\bnot\s+(?:yet|now|ideal|suitable|recommended|right|the\s+(?:one|right)|meant|made|designed"
    r"|compatible|for|a\s+(?:(?:good|great)\s+)?(?:fit|choice|pick|match))\b"
    r"|\b(?:wouldn['’]t|would\s+not|don['’]t|do\s+not)\s+(?:jump|go|get|pick|choose|buy|recommend"
    r"|suggest|start|use|try|bother)\b"
    r"|\btoo\s+(?:big|much|fast|slow|small|large|advanced|young|old|expensive|pricey|early|soon"
    r"|strong|mature|far|high|low|heavy|loose|tight|little)\b"
    r"|\bmore\s+than\s+(?:he|she|you|they|it|your\s+\w+)\s+(?:needs?|wants?)\b"
    r"|\b(?:won['’]t|wouldn['’]t|would\s+not|doesn['’]t|don['’]t|does\s+not|do\s+not|will\s+not"
    r"|can['’]t|cannot|isn['’]t|aren['’]t)\s+(?:fit|work|suit|match)\b"
    r"|\b(?:fits?|works?)\s+only\b|\bonly\s+(?:fits?|works?)\b"
    r"|\b(?:big|bigger|large|larger)\s+(?:jump|leap|step)\b"
    r"|\ba\s+(?:bit|little)\s+(?:soon|early|young|old|big|much|advanced|pricey|expensive)\b"
    # over / above / outside / beyond (your) ($12) budget
    r"|\b(?:over|above|outside|beyond|exceeds?|past)\s+(?:(?:your|the|his|her|their|that|this)\s+)?"
    r"(?:(?:US)?\$\s?[\d.,]+\s+)?budget\b"
    # meant / made / geared ... for older (babies), for older kids; never "3 and older"
    r"|\b(?:meant|made|designed|intended|geared|aimed|built|suited)\b[^.;:!?]{0,30}?"
    r"(?<!\band\s)(?<!\bor\s)\bolder\b"
    r"|\bfor\s+older\b"
    # for (fits, works with) wide-neck bottles only; never "for the only ..." or "only $9.99"
    r"|\b(?:for|fits?|works?\s+with)\s+[^;:!?,]{1,40}?(?<!\bthe)\s+only\b(?!\s*(?:US\$|\$|\d))",
    re.IGNORECASE,
)
# A short lead-in before a colon that carries its caution to what follows ("One caution: ...").
_LEAD_IN = re.compile(
    r"\b(?:caution|catch|careful|note|warning|caveat|however|but|heads[- ]?up)\b", re.I
)
_COLON = re.compile(r":\s")
# A unit that opens with a pronoun ("It is for wide-neck bottles, so it would not suit yours."):
# its rule-out is about the product the unit before it named, when it names none itself.
_PRONOUN_OPENER = re.compile(
    r"^\W*(?:(?:but|however|though|still|sadly|unfortunately|and)\b[\s,]*)?"
    r"(?:it|it['’]s|its|they|they['’]re|their|that|that['’]s|this|these|those|both|either"
    r"|neither)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _Word:
    folded: str
    raw: str
    start: int


def _name_words(text: str, offset: int = 0) -> list[_Word]:
    return [
        _Word(m.group().casefold(), m.group(), offset + m.start())
        for m in _NAME_WORD.finditer(text)
    ]


def _sentences(text: str) -> list[tuple[int, int]]:
    """The answer's units as (start, end) spans: sentences, and each line on its own."""
    spans, start = [], 0
    for brk in _SENTENCE_BREAK.finditer(text):
        if "\n" not in brk.group() and _ABBREVIATION.search(text, max(0, start - 1), brk.start()):
            continue
        spans.append((start, brk.start()))
        start = brk.end()
    spans.append((start, len(text)))
    return [(a, b) for a, b in spans if text[a:b].strip()]


@dataclass(frozen=True)
class _RuledOut:
    """`spans`: the parts of the answer that rule something out. `back`: for each unit that opens
    with a pronoun and rules something out in its first part, (that unit's span, the span of the
    unit before it), so its rule-out can carry back to the product named there."""

    spans: list[tuple[int, int]]
    back: list[tuple[tuple[int, int], tuple[int, int]]]


def _ruled_out_spans(text: str) -> _RuledOut:
    """The parts of the answer that rule something out: each unit split at its colons, a part
    counting when it holds a rule-out phrase (`_RULE_OUT`) or follows a short lead-in (four words
    or fewer) that holds one or a word such as "caution" or "note". A unit that opens with a
    pronoun ("It", "They", "That one", "These") and rules something out in its first part is
    also noted with the unit before it (`_RuledOut.back`)."""
    spans: list[tuple[int, int]] = []
    back: list[tuple[tuple[int, int], tuple[int, int]]] = []
    previous: tuple[int, int] | None = None
    for start, end in _sentences(text):
        parts, at = [], start
        for colon in _COLON.finditer(text, start, end):
            parts.append((at, colon.start()))
            at = colon.end()
        parts.append((at, end))
        carry = False
        for i, (a, b) in enumerate(parts):
            part = text[a:b]
            cued = _RULE_OUT.search(part) is not None
            if cued or carry:
                spans.append((a, b))
            if i == 0 and cued and previous and _PRONOUN_OPENER.match(part):
                back.append(((start, end), previous))
            carry = len(_name_words(part)) <= 4 and (cued or _LEAD_IN.search(part) is not None)
        previous = (start, end)
    return _RuledOut(spans, back)


def _priced_at(card: ProductCard, value: Decimal) -> bool:
    """Whether the card's price (its low or its high end) is `value`, to the cent."""
    target = _round(value, 2)
    return target is not None and any(
        price is not None and _round(Decimal(str(price)), 2) == target
        for price in (card.price_low, card.price_high)
    )


def _written_as_a_name(words: list[_Word]) -> bool:
    """At least two of the words are written as a name: capitalized, or holding a digit."""
    return sum(1 for w in words if w.raw[0].isupper() or any(c.isdigit() for c in w.raw)) >= 2


@dataclass(frozen=True)
class NamedProducts:
    """The observed products an answer names, each in the order of its first mention. `clear`:
    named clearly (name and price, or the title's start) and never in a part that rules
    something out, so code may cite them (precision first). `mentioned`: every product it names
    or may name (one of their prices, or a looser match of their title), ruled out or not, for
    the repair flag."""

    clear: list[str]
    mentioned: list[str]


@dataclass
class _UnitNames:
    """One unit of the answer (a sentence or line): where each product is named in it, clearly
    (`clear`) or loosely (`loose`: a mid-title run or a model code), as word positions."""

    start: int
    end: int
    clear: dict[str, list[int]] = field(default_factory=dict)
    loose: dict[str, list[int]] = field(default_factory=dict)


def _at(found: dict[str, list[int]], product_id: str, position: int) -> None:
    found.setdefault(product_id, []).append(position)


def _scan_names(
    text: str, observed: Mapping[str, ProductCard], shopper_text: str
) -> tuple[list[NumberClaim], list[list[str]], list[_UnitNames]]:
    """The answer's money figures, the observed products priced at each (`owners`), and per
    unit where products are named (`named_products` gives the rules)."""
    titles = {pid: [w.folded for w in _name_words(card.title)] for pid, card in observed.items()}
    padded = {pid: f" {' '.join(words)} " for pid, words in titles.items()}
    places: dict[str, dict[str, list[int]]] = {}  # each title's words, with where they stand
    for pid, title in titles.items():
        for k, word in enumerate(title):
            places.setdefault(pid, {}).setdefault(word, []).append(k)
    in_titles = Counter(word for words in titles.values() for word in set(words))
    shopper = {w.folded for w in _name_words(shopper_text)}
    money = [claim for claim in number_claims(text) if claim.kind == "money"]
    owners = [[pid for pid, card in observed.items() if _priced_at(card, c.value)] for c in money]

    def unique(pid: str, run: list[str]) -> bool:
        phrase = f" {' '.join(run)} "
        return not any(phrase in padded[other] for other in padded if other != pid)

    units: list[_UnitNames] = []
    for start, end in _sentences(text):
        unit = _UnitNames(start, end)
        words = _name_words(text[start:end], start)
        # A price only one observed product has: a price several share names none of them.
        sole = {
            who[0]
            for claim, who in zip(money, owners, strict=True)
            if start <= claim.start < end and len(who) == 1
        }
        lacks = claims_absence(text[start:end])
        for pid, title in titles.items():
            own = set(title)
            if pid in sole:
                for w in words:
                    if (
                        w.folded in own
                        and in_titles[w.folded] == 1
                        and len(w.folded) >= 3
                        and not w.folded.isdigit()
                        and w.folded not in _NAME_STOPWORDS
                    ):
                        _at(unit.clear, pid, w.start)
                        break
            for w in words:
                if (
                    len(w.folded) >= 3
                    and _MODEL_CODE.search(w.folded)
                    and w.folded in own
                    and in_titles[w.folded] == 1
                    and w.folded not in shopper
                ):
                    _at(unit.loose, pid, w.start)
            at = places.get(pid, {})
            for i in range(len(words)):
                for k in at.get(words[i].folded, ()):
                    if i and k and words[i - 1].folded == title[k - 1]:
                        continue  # inside a longer run, counted from where that run starts
                    n = 0
                    while i + n < len(words) and k + n < len(title):
                        if words[i + n].folded != title[k + n]:
                            break
                        n += 1
                    run = words[i : i + n]
                    folded = [w.folded for w in run]
                    if (
                        n >= 2
                        and any(w not in shopper for w in folded)
                        and any(w not in _NAME_STOPWORDS for w in folded)
                        and _written_as_a_name(run)
                        and unique(pid, folded)
                    ):
                        _at(unit.clear if k == 0 and not lacks else unit.loose, pid, run[0].start)
        units.append(unit)
    return money, owners, units


def named_products(
    text: str, observed: Mapping[str, ProductCard], *, shopper_text: str = ""
) -> NamedProducts:
    """Which of `observed` (this turn's search hits, records and partner offers, by ID) the answer
    text names. Words are compared case-insensitively, as runs of letters and digits; a title's
    words are unique to it when no other observed title has them. Per unit (a sentence or line):

    - **Name and price** (clear): the unit states a money figure that is the price (low or high
      end, to the cent) of this product and of no other observed product, and a word of its
      title that no other observed title has (not a stopword or a bare number, three characters
      or more): "the kingheroes set at $16.99". A price several observed products share names
      none of them this way.
    - **Title start** (clear): the unit has a run of two or more words from the start of the
      product's title, in that order ("Philips One by Sonicare"), that no other observed title
      has, holding a word the shopper didn't write and a word that isn't a stopword, written as a
      name (at least two of its words capitalized or holding a digit), in a unit that doesn't
      claim the store lacks something ("we don't carry the PlayStation 5 Console").
    - **Title words** (mentioned): the same run anywhere in the title ("Zest Rubber"), or a
      model code that only this title has ("HY1200"), in any unit.
    - **Price** (mentioned): a money figure anywhere equal to the product's price.

    The shopper's own words never identify a product alone, so their name for something the store
    lacks never matches an accessory's title. A product named or priced anywhere in a part that
    rules something out (`_ruled_out_spans`: "One caution: I'd skip the Level 4 ...", "too big a
    leap", "fits only wide-neck bottles", "over your budget") is never `clear`: an answer may
    mention a product only to rule it out, and code must never cite that one. So is a product
    named in the unit before a pronoun-led rule-out that names nothing itself ("There's also the
    Level 4 at $14.49. It is for wide-neck bottles only."). Telling the two apart is a
    heuristic, so it errs toward leaving a product to the repair round."""
    if not observed or not text.strip():
        return NamedProducts([], [])
    money, owners, units = _scan_names(text, observed, shopper_text)
    clear: dict[str, int] = {}
    mentioned: dict[str, int] = {}
    positions: dict[str, list[int]] = {}  # every place each product is named or priced

    def note(found: dict[str, int], product_id: str, at: int) -> None:
        found[product_id] = min(found.get(product_id, at), at)
        positions.setdefault(product_id, []).append(at)

    for claim, who in zip(money, owners, strict=True):
        for pid in who:
            note(mentioned, pid, claim.start)
    for unit in units:
        for pid, ats in unit.clear.items():
            for at in ats:
                note(clear, pid, at)
                note(mentioned, pid, at)
        for pid, ats in unit.loose.items():
            for at in ats:
                note(mentioned, pid, at)
    ruling = _ruled_out_spans(text)
    spans = list(ruling.spans)
    for (a, b), before in ruling.back:
        if not any(a <= at < b for ats in positions.values() for at in ats):
            spans.append(before)  # the pronoun's product is the one the unit before named
    ruled = {
        pid for pid, ats in positions.items() if any(a <= at < b for a, b in spans for at in ats)
    }
    clear = {pid: at for pid, at in clear.items() if pid not in ruled}
    return NamedProducts(
        clear=sorted(clear, key=lambda pid: (clear[pid], pid)),
        mentioned=sorted(mentioned, key=lambda pid: (mentioned[pid], pid)),
    )


def attributed_prices(
    text: str, observed: Mapping[str, ProductCard], *, shopper_text: str = ""
) -> list[tuple[NumberClaim, list[str]]]:
    """Each money figure in `text`, with the observed products its own unit names clearly (name
    and price, or the title's start, as `named_products` reads them, a rule-out included) whose
    price it is: the products the figure is said of, by the answer's words. The end-to-end eval's
    price exactness reads it (ARCHITECTURE.md Section 10); the answer checks don't."""
    if not observed:
        return [(claim, []) for claim in number_claims(text) if claim.kind == "money"]
    money, owners, units = _scan_names(text, observed, shopper_text)
    out: list[tuple[NumberClaim, list[str]]] = []
    for claim, who in zip(money, owners, strict=True):
        unit = next((u for u in units if u.start <= claim.start < u.end), None)
        out.append((claim, [pid for pid in who if unit is not None and pid in unit.clear]))
    return out


# --- checking, repairing, finalizing -----------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    """`unverified` holds every figure that fails (finalize flags them all); the ones among them
    that only an approximate value supports, with no marker right before them, are also in
    `unmarked_approximate`, for their own repair line. `absence_after_failed_search` and
    `partner_prose_without_tag` are the two prose rules (module docstring): they ask for a
    rewrite and change nothing in the text. `uncited` holds the observed products an answer that
    cites nothing names (`NamedProducts.mentioned`; it fails the check), and `named` those it
    names clearly outside a rule-out (`NamedProducts.clear`), which finalize cites when the
    answer still cites nothing (and holds no empty sources block)."""

    unverified: list[NumberClaim]
    bad_citations: list[str]
    unmarked_approximate: list[NumberClaim] = field(default_factory=list)
    absence_after_failed_search: bool = False
    partner_prose_without_tag: bool = False
    uncited: list[str] = field(default_factory=list)
    named: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return (
            not self.unverified
            and not self.bad_citations
            and not self.absence_after_failed_search
            and not self.partner_prose_without_tag
            and not self.uncited
        )


def check_answer(
    draft: DraftAnswer,
    pool: NumberPool,
    citable: Mapping[str, CitationCatalog],
    *,
    search_failed: bool = False,
    partners_suggestable: bool = False,
    shopper_text: str = "",
    observed: Mapping[str, ProductCard] | None = None,
    in_cart: Collection[str] = (),
) -> CheckResult:
    """The figures (in the text, then in the suggestion's reason) the pool does not support, and
    the cited IDs that are not citable this turn. A figure only an approximate value supports
    passes when an approximation word or sign directly precedes it (module docstring).

    `search_failed`: part of the store was left unsearched this turn (a "we don't carry" is then
    flagged). `partners_suggestable`: partners are off and the button can be suggested (a call to
    action with no `<suggest_partners>` tag is then flagged, unless `shopper_text`, the shopper's
    latest message, itself mentions partners). Both flags default to off. `observed`: the cards
    of the products this turn's results showed (`TurnEvidence.cards`: hits, records, partner
    offers and the cart's lines); an answer that cites none of the citable IDs but names some of
    them (`named_products`, with `shopper_text`) fails, with those products in `uncited`, except
    the ones in `in_cart` (`TurnEvidence.in_cart`): a reply about the cart names its lines, which
    the shopper sees in the cart. The cart's titles still count when names are matched, so a
    name a cart line shares is no product's own. None checks nothing. An answer that ends with an
    empty sources block (`DraftAnswer.sources_block` and no ID: the model citing nothing on
    purpose) is never sent back for naming products."""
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
    uncited: list[str] = []
    named: list[str] = []
    # An empty sources block is the model's own "none" (it offers none of what it names): no
    # repair round for it, on a first draft too.
    none_on_purpose = draft.sources_block and not draft.cited
    citing = any(i in citable for i in [*draft.cited, *draft.loose_cited])
    if observed and not citing and not none_on_purpose:
        found = named_products(draft.text, observed, shopper_text=shopper_text)
        uncited = [pid for pid in found.mentioned if pid not in in_cart]
        named = [pid for pid in found.clear if pid not in in_cart]
    return CheckResult(
        unverified=unverified,
        bad_citations=[product_id for product_id in draft.cited if product_id not in citable],
        unmarked_approximate=unmarked,
        uncited=uncited,
        named=named,
        absence_after_failed_search=search_failed and claims_absence(draft.text),
        partner_prose_without_tag=(
            partners_suggestable
            and draft.suggest_reason is None
            and not names_partners(shopper_text)
            and points_at_partner_button(draft.text)
        ),
    )


def _titled(product_ids: Iterable[str], cards: Mapping[str, ProductCard]) -> str:
    """`ID ("title")`, each title cut at 60 characters, for a repair line."""
    parts = []
    for product_id in product_ids:
        card = cards.get(product_id)
        title = "" if card is None else card.title
        cut = title if len(title) <= 60 else title[:59].rstrip() + "…"
        parts.append(f'{product_id} ("{cut}")' if cut else product_id)
    return ", ".join(parts)


def _figures(claims: Iterable[NumberClaim]) -> str:
    return ", ".join(
        dict.fromkeys(
            claim.raw if claim.where == "text" else f"{claim.raw} (in <suggest_partners>)"
            for claim in claims
        )
    )


def repair_note(result: CheckResult, cards: Mapping[str, ProductCard] | None = None) -> str:
    """The message that sends a failed answer back to the model for its one rewrite ("" when the
    answer passed). `cards` gives the titles of the products an uncited answer names."""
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
    if result.uncited:
        lines.append(
            "- Your answer seems to name products from this turn's results but cites none of "
            f"them: {_titled(result.uncited, cards or {})}. Cite every product your answer "
            "recommends or offers as a real option: end with the sources block, <sources>ID, "
            "ID</sources>, holding their IDs in the order you mention them, so the shopper sees "
            "their cards. Leave out a product you mention only to rule it out, and any your answer "
            "doesn't name; if it offers none of these, end with an empty <sources></sources>."
        )
    lines.append("Then write the whole answer again, in the same format.")
    return "\n".join(lines)


@dataclass(frozen=True)
class FinalAnswer:
    """What the shopper gets. `flagged` holds the figures wrapped in `UNVERIFIED_OPEN` and
    `UNVERIFIED_CLOSE` (as written, in text order); `dropped` holds the cited IDs left out;
    `attached` holds the IDs code cited for an answer that cited nothing (`CheckResult.named`)."""

    text: str
    citations: list[CitationEvent]
    suggest: SuggestPartners | None
    flagged: list[str]
    dropped: list[str]
    attached: list[str] = field(default_factory=list)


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
    from `cards`, and keep the suggestion only while partners are off and its reason is non-empty
    and fully verified (a suggestion with an unchecked figure is dropped, not masked). A citable
    ID without a card is dropped with a warning (every citable ID has one, so it never should
    be). When no citation is left, the products the answer names clearly outside a rule-out
    (`result.named`) are cited in code, in the order the answer first names them, unless the
    draft ends with an empty sources block: that is the model citing nothing on purpose (its
    answer offers none of the products it names), so code cites nothing either."""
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
    attached: list[str] = []
    none_on_purpose = draft.sources_block and not draft.cited
    if not citations and not none_on_purpose:
        for product_id in result.named:
            if product_id in citable and product_id in cards:
                citations.append(
                    CitationEvent(
                        product_id=product_id, catalog=citable[product_id], card=cards[product_id]
                    )
                )
                attached.append(product_id)
    return FinalAnswer(
        text=text,
        citations=citations,
        suggest=suggest,
        flagged=flagged,
        dropped=dropped,
        attached=attached,
    )
