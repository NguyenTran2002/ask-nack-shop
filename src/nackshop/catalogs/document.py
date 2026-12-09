"""The product document: the one shared function that renders a record as plain text (Catalogs
seat). That text is what gets embedded, keyword-indexed and read by the model (ARCHITECTURE.md
4.3). The Retrieval seat's real index builds import `render_document`.

Layout: the title on the first line, then one labelled line per field, always in the same order
(`_ORDER`), whatever order `fields` lists them in. A field the record lacks is left out entirely,
so no line ever says "nan" or "None". A price carries its listing year, and a color carries the
label that says a model judged it from the photo.
"""

import re
from collections.abc import Sequence
from typing import Literal, get_args

from nackshop.catalogs.cleaning import clean_text
from nackshop.contracts.colors import COLOR_PROVENANCE, ColorRecord
from nackshop.contracts.products import Age, Price, ProductRecord

DocField = Literal[
    "title", "category", "about", "specs", "description", "price", "age", "brand", "color"
]
# Settled by the field-combination study (ARCHITECTURE.md Section 10; reports/catalogs/
# field-study.md): `v09_all`, every field, the plan's decision rule's pick.
DEFAULT_FIELDS: tuple[DocField, ...] = (
    "title",
    "category",
    "about",
    "description",
    "specs",
    "price",
    "age",
    "brand",
    "color",
)

# The order lines appear in: identity first, then what the shopper filters on, then the long text.
_ORDER: tuple[DocField, ...] = (
    "title",
    "brand",
    "category",
    "price",
    "age",
    "color",
    "about",
    "description",
    "specs",
)


# The 2020 specs carry an `ASIN:` line that names a different product than the listing's own URL
# in 107 rows. The document rewrites it to the record's own id (the record's `specs` stays
# verbatim), so a specs variant never sends a search, or the model, to the wrong product, and an
# exact-ASIN search still finds the right one.
_ASIN_SEGMENT = re.compile(r"ASIN\s*:", re.IGNORECASE)
_SEGMENT_SEPARATOR = re.compile(r"\s*\|\s*")


def _specs_text(record: ProductRecord) -> str | None:
    text = clean_text(record.specs)
    if text is None:
        return None
    parts = [
        f"ASIN: {record.id}" if _ASIN_SEGMENT.match(part) else part
        for part in _SEGMENT_SEPARATOR.split(text)
        if part
    ]
    return " | ".join(parts) or None


def _money(amount: float) -> str:
    return f"${amount:,.2f}"


def _price_text(price: Price) -> str:
    amount = _money(price.low)
    if price.high != price.low:
        amount += f" - {_money(price.high)}"
    return f"{amount} ({price.listed_year} listing)"


def _bound(months: int) -> tuple[int, str]:
    """A bound as (number, unit): whole years from 12 months up, months otherwise."""
    if months >= 12 and months % 12 == 0:
        return months // 12, "year"
    return months, "month"


def _quantity(number: int, unit: str) -> str:
    return f"{number} {unit}" + ("" if number == 1 else "s")


def _age_text(age: Age) -> str:
    low = _bound(age.min_months) if age.min_months is not None else None
    high = _bound(age.max_months) if age.max_months is not None else None
    if low is not None and high is None:
        return f"{_quantity(*low)} and up"
    if low is None and high is not None:
        return f"up to {_quantity(*high)}"
    assert low is not None and high is not None  # an Age has at least one bound
    if low == high:
        return _quantity(*low)
    if low[1] == high[1]:
        return f"{low[0]} to {_quantity(*high)}"
    return f"{_quantity(*low)} to {_quantity(*high)}"


def _color_text(color: ColorRecord | None) -> str | None:
    if color is None or color.color_primary is None:
        return None
    named = [c for c in (color.color_primary, color.color_secondary) if c is not None]
    return f"{', '.join(named)} ({COLOR_PROVENANCE})"


def _field_text(record: ProductRecord, color: ColorRecord | None, field: DocField) -> str | None:
    """The line for one field, or None when the record has nothing for it."""
    match field:
        case "title":
            return clean_text(record.title)
        case "brand":
            brand = clean_text(record.brand)
            return f"Brand: {brand}" if brand else None
        case "category":
            path = [p for p in (clean_text(p) for p in record.category_path) if p]
            return "Category: " + " > ".join(path) if path else None
        case "price":
            return f"Price: {_price_text(record.price)}" if record.price else None
        case "age":
            return f"Recommended age: {_age_text(record.age)}" if record.age else None
        case "color":
            text = _color_text(color)
            return f"Color: {text}" if text else None
        case "about":
            about = clean_text(record.about)
            return f"About: {about}" if about else None
        case "description":
            description = clean_text(record.description)
            return f"Description: {description}" if description else None
        case "specs":
            specs = _specs_text(record)
            return f"Specs: {specs}" if specs else None


def render_document(
    record: ProductRecord,
    color: ColorRecord | None = None,
    fields: Sequence[DocField] = DEFAULT_FIELDS,
) -> str:
    """The record's document with the chosen `fields`: same input, same text; a field the record
    lacks is left out (never "nan" or "None"); a price is shown with its listing year.

    Raises ValueError for another product's color row or a field name that is not a `DocField`
    (so a typo such as "colour" can't silently drop a field).

    Acceptance test: tests/acceptance/catalogs/test_document.py.
    """
    if color is not None and color.product_id != record.id:
        raise ValueError(f"color row is for {color.product_id}, not {record.id}")
    wanted = set(fields)
    if unknown := sorted(wanted - set(get_args(DocField))):
        raise ValueError(f"unknown document field(s): {', '.join(map(repr, unknown))}")
    wanted.add("title")  # every document starts with the title, whatever the choice
    lines = [_field_text(record, color, field) for field in _ORDER if field in wanted]
    return "\n".join(line for line in lines if line)
