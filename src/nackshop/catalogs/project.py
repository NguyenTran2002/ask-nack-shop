"""The project catalog (2020): raw rows to product records (Catalogs seat).

The cleaning rules are the decisions in reports/catalogs/2020-quirks.md (section 12). Cleaning is
mechanical: nothing is rewritten by a model, and what no clear rule can clean stays as written.
"""

import re
from typing import Any

import pandas as pd

from nackshop.catalogs.cleaning import clean_text, split_segments
from nackshop.contracts.ids import main_image_url, product_id_from_url, split_image_field
from nackshop.contracts.products import LISTED_YEAR, Age, Price, ProductRecord

_CATALOG = "project-2020"

# --- price -----------------------------------------------------------------------------------

_RANGE = re.compile(r"\$\s*([\d,]+\.\d{1,2})\s*-\s*\$\s*([\d,]+\.\d{1,2})")
# The first amount of a messy price: "$6.94 $ 6 . 94", "$ 19 99 $39.95 <css>", "$ 12 63".
# Dollars, then cents after a "." or a space, and the amount ends at a space or the end.
_FIRST_AMOUNT = re.compile(r"\$\s*(\d[\d,]*)(?:\.(\d{1,2})|\s(\d{2}))?(?=\s|$)")
# A range ending at $9,999.99 is a placeholder ceiling in the source (6 listings, e.g.
# "$61.81 - $9,999.99" for a mini trampoline), not a real price: only its lower end is believed.
PLACEHOLDER_CEILING = 9999.99


def parse_price(text: object) -> Price | None:
    """The 2020 `Selling Price` text as a price, or None when it holds no amount ("Total price:",
    "from 2 sellers", "Currently unavailable.", NaN, ...). A range gives `low < high`; the messy
    forms give their first amount (the current price, not the list price)."""
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    if range_match := _RANGE.fullmatch(stripped):
        low, high = (float(g.replace(",", "")) for g in range_match.groups())
    elif amount := _FIRST_AMOUNT.match(stripped):
        dollars, cents_dot, cents_space = amount.groups()
        cents = cents_dot or cents_space or "0"
        low = high = float(f"{dollars.replace(',', '')}.{cents}")
    else:
        return None
    if high == PLACEHOLDER_CEILING and low < high:
        high = low
    if low <= 0 or low > high:
        return None
    return Price(low=low, high=high, raw=text, listed_year=LISTED_YEAR[_CATALOG])


# --- age -------------------------------------------------------------------------------------

_AGE_IN_SPEC = re.compile(r"Manufacturer\s*recommended\s*age:\s*([^|]*)", re.IGNORECASE)
# "3yearsandup", "4-12years", "36months-15years", "5month-1years" (spaces are lost in the source).
_AGE = re.compile(
    r"(\d+(?:\.\d+)?)(months?|years?)?(?:-(\d+(?:\.\d+)?)(months?|years?))?(andup)?",
    re.IGNORECASE,
)


def _months(amount: str, unit: str) -> int:
    return round(float(amount) * (12 if unit.lower().startswith("year") else 1))


def parse_age(spec: object) -> tuple[Age | None, str | None]:
    """The manufacturer's recommended age found in a Product Specification text.

    Returns `(age, contradictory_raw)`: `age` is None when there is none, or when the text can't
    be read as an age; `contradictory_raw` is the text only when it parsed but its lower bound is
    above its upper bound (e.g. "18-8years", a unit lost in the source), so the caller can keep it.
    """
    if not isinstance(spec, str) or not (found := _AGE_IN_SPEC.search(spec)):
        return None, None
    raw = clean_text(found.group(1))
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


# --- text fields -----------------------------------------------------------------------------

_FIT_BOILERPLATE = "Make sure this fits by entering your model number."
# Scraped page text in Technical Details (section 8 of the quirks report).
_RETURN_POLICY = re.compile(r"Go to [Yy]our [Oo]rders (?:and|to) start the return.*?Ship it!")
_REVIEWS_UI = "show up to 2 reviews by default"


def clean_about(value: object) -> str | None:
    """About Product without the "Make sure this fits..." bullet; the bullets stay joined by
    " | ". None when nothing is left."""
    bullets = [b for b in split_segments(value) if b != _FIT_BOILERPLATE]
    return " | ".join(bullets) or None


def clean_specs(value: object) -> str | None:
    """Product Specification as text: segments trimmed and joined by " | ", wording untouched."""
    return " | ".join(split_segments(value, re.compile(r"\|"))) or None


def clean_description(value: object) -> str | None:
    """Technical Details without the return-policy lines and the "show up to 2 reviews by default"
    page text; None when nothing is left."""
    if not isinstance(value, str):
        return None
    text = _RETURN_POLICY.sub(" ", value).replace(_REVIEWS_UI, " ")
    return " | ".join(split_segments(text)) or None


# --- records ---------------------------------------------------------------------------------


def _record(row: dict[str, Any], product_id: str) -> ProductRecord | None:
    title = clean_text(row.get("Product Name"))
    if title is None:
        return None
    age, contradictory_age = parse_age(row.get("Product Specification"))
    extras: dict[str, Any] = {}
    if (model_number := clean_text(row.get("Model Number"))) is not None:
        extras["model_number"] = model_number
    if contradictory_age is not None:
        extras["age_raw"] = contradictory_age
    return ProductRecord(
        id=product_id,
        catalog=_CATALOG,
        title=title,
        category_path=split_segments(row.get("Category")),
        price=parse_price(row.get("Selling Price")),
        age=age,
        about=clean_about(row.get("About Product")),
        specs=clean_specs(row.get("Product Specification")),
        description=clean_description(row.get("Technical Details")),
        main_image_url=main_image_url(split_image_field(row.get("Image"))),
        source_url=clean_text(row.get("Product Url")),
        extras=extras,
    )


def build_project_records(raw: pd.DataFrame) -> list[ProductRecord]:
    """The raw 2020 rows (the pinned file's columns) as project-2020 records: one per product ID
    (a duplicate keeps its first row), prices as 2020 listings, the main photo by
    `nackshop.contracts.ids`. Never modifies `raw`.

    Acceptance test: tests/acceptance/catalogs/test_records.py.
    """
    records: list[ProductRecord] = []
    seen: set[str] = set()
    for row in raw.to_dict("records"):  # a copy: `raw` is never touched
        url = row.get("Product Url")
        product_id = product_id_from_url(url) if isinstance(url, str) else None
        if product_id is None or product_id in seen:
            continue
        seen.add(product_id)
        if (record := _record(row, product_id)) is not None:
            records.append(record)
    return records
