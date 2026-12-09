"""Mechanical text cleaning shared by both catalogs (decisions: reports/catalogs/2020-quirks.md).

Every function is pure and rule-based. No model rewrites listing text; anything a clear rule
can't clean stays as written.
"""

import html
import re

from nackshop.contracts.products import Age

# Invisible characters that are never part of a product's wording: zero-width space, non-joiner,
# joiner, left-to-right and right-to-left marks, word joiner, invisible separator, soft hyphen,
# byte-order mark.
_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u200e\u200f\u2060\u2063\u00ad\ufeff]")
# `html.unescape` decodes a few legacy entities even without their semicolon, which fixes "&amp"
# and "&quot" but turns "durable&not bend" into "durable\u00ac bend". "&not" not followed by a
# semicolon or an entity name is the English word, so it stays as written.
_NOT_WORD = re.compile(r"&not(?!;|[A-Za-z]+;)")
_SPACES = re.compile(r"\s+")
_BULLET_SEPARATOR = re.compile(r"\s*\|\s*")


def clean_text(value: object) -> str | None:
    """A source string with HTML entities decoded, zero-width characters removed, every run of
    whitespace (non-breaking spaces included) made one space, and the ends trimmed. None for a
    missing value (NaN, None, non-text) or text that is empty after cleaning."""
    if not isinstance(value, str):
        return None
    text = _ZERO_WIDTH.sub("", html.unescape(_NOT_WORD.sub("&amp;not", value)))
    text = _SPACES.sub(" ", text).strip()
    return text or None


def split_segments(value: object, separator: re.Pattern[str] = _BULLET_SEPARATOR) -> list[str]:
    """The cleaned, non-empty pieces of a `|`-joined field, in order."""
    if not isinstance(value, str):
        return []
    pieces = (clean_text(piece) for piece in separator.split(value))
    return [piece for piece in pieces if piece]


# Category names that present the store as Amazon (F1). The agent and the shopper see the whole
# path, so every level is checked, by exact name. Renamed: the name without "Amazon". Dropped:
# Amazon programs and promotions the store doesn't run; the levels below move up. Kept on
# purpose: "AmazonBasics Accessories", a brand line (brand names stay as they are).
_CATEGORY_RENAMES: dict[str, str] = {
    "Amazon Devices & Accessories": "Devices & Accessories",
    "Amazon Device Accessories": "Device Accessories",
    "Amazon Devices": "Devices",
    "Amazon Fashion Deals": "Fashion Deals",
}
_CATEGORY_DROPS = frozenset(
    {
        "SNAP EBT on Amazon",
        "Amazon Student Exclusive - 20% Off Groceries",
        "Top Selection from AmazonPets",
    }
)


def clean_category_path(path: list[str]) -> list[str]:
    """A cleaned category path (top level first) without a level that names Amazon: renamed or
    dropped by exact name, as above. A path with nothing left is empty, like a record with no
    category. Returns a new list."""
    return [_CATEGORY_RENAMES.get(name, name) for name in path if name not in _CATEGORY_DROPS]


# "3yearsandup", "4-12years", "36months-15years", "5month-1years". Spaces are removed first, so
# the 2020 text (spaces lost in the source) and the 2023 text ("6 months - 5 years") read alike.
_AGE = re.compile(
    r"(\d+(?:\.\d+)?)(months?|years?)?(?:-(\d+(?:\.\d+)?)(months?|years?))?(andup)?",
    re.IGNORECASE,
)


def _months(amount: str, unit: str) -> int:
    return round(float(amount) * (12 if unit.lower().startswith("year") else 1))


def parse_age_text(value: object) -> tuple[Age | None, str | None]:
    """A manufacturer-recommended-age text ("3 years and up", "4-12years") as an `Age`.

    Returns `(age, contradictory_raw)`: `age` is None when there is no text or it can't be read
    as an age; `contradictory_raw` is the text only when it parsed but its lower bound is above its
    upper bound (e.g. "18-8years", a unit lost in the source), so the caller can keep it.
    """
    raw = clean_text(value)
    if raw is None or not (match := _AGE.fullmatch(raw.replace(" ", ""))):
        return None, None
    low, low_unit, high, high_unit, and_up = match.groups()
    if and_up and high is None and low_unit:
        return Age(min_months=_months(low, low_unit), max_months=None, raw=raw), None
    if high is None or high_unit is None or and_up:
        return None, None
    minimum, maximum = _months(low, low_unit or high_unit), _months(high, high_unit)
    if minimum > maximum:
        return None, raw
    return Age(min_months=minimum, max_months=maximum, raw=raw), None
