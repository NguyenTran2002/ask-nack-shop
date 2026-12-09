"""The extended range (2023): the selected raw records to product records (Catalogs seat).

Source: McAuley-Lab/Amazon-Reviews-2023 `meta_*` records (research use only). The rules are
mechanical, like the 2020 ones (reports/catalogs/2023-notes.md): nothing is rewritten by a model.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

import pandas as pd

from nackshop.catalogs.cleaning import clean_category_path, clean_text, parse_age_text
from nackshop.contracts.products import LISTED_YEAR, PRODUCT_ID_PATTERN, Price, ProductRecord

_CATALOG = "extended-2023"
_PRODUCT_ID = re.compile(PRODUCT_ID_PATTERN)
# Real HTML tags only, so a seller's note in angle brackets ("<PRICE for 1PC ONLY>") stays. These
# are all the tag names the selected records use (`br`, `b`, `p`, `strong`, `li`, `ul`, `em`,
# `h3`, `span`, `img`) plus their obvious relatives.
_TAGS = re.compile(
    r"</?(?:br|b|i|u|p|em|strong|li|ul|ol|h[1-6]|span|div|img|a|table|tr|td|th|font|sup|sub)(?=[\s/>])[^>]*>",
    re.IGNORECASE,
)
# Amazon's grocery byline: a lowercase "by" and a run of spaces ("by             Organic Valley"),
# matched on the raw value because cleaning collapses the spaces. Brands that start with By (By The
# Cup, BY BENYAR) are part of the name.
_BYLINE = re.compile(r"by\s{2,}(?=\S)")
# Detail keys that hold the manufacturer's recommended age, best first.
_AGE_KEYS = ("Manufacturer recommended age", "Our Recommended age")
# A string price is one plain amount: optional "$", digits with optional comma thousands
# separators, optional decimals (the same pattern the selection used: PRICE_STRING_RE in
# manifests/select_extended_2023.py). "from 24.24", "-", ranges and words are not prices.
_PRICE_STRING = re.compile(r"\$?\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)")

# Three departments have no record with a category list at all, so no top-level name can be learned
# from the data; their names come from this table (decision F29).
_FALLBACK_NAMES: dict[str, str] = {
    "Amazon_Fashion": "Clothing, Shoes & Jewelry",
    "All_Beauty": "Beauty & Personal Care",
    "Health_and_Personal_Care": "Health & Household",
}


def product_page_url(product_id: str) -> str:
    """The store-page address for a 2023 product ASIN. The raw 2023 records have no URL, so records
    never store one (some built links are dead); the app builds a link only when it needs one.
    Raises `ValueError` for anything that is not a product id (`PRODUCT_ID_PATTERN`)."""
    if not _PRODUCT_ID.fullmatch(product_id):
        raise ValueError(f"not a product id: {product_id!r}")
    return f"https://www.amazon.com/dp/{product_id}"


def parse_price(value: object) -> Price | None:
    """A 2023 `price` (a JSON number, or a string holding one plain amount) as a 2023 listing, or
    None when there is no amount (missing, zero, negative, "None", ranges, anything else)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        amount, raw = float(value), f"${value:,.2f}"
    elif isinstance(value, str) and (match := _PRICE_STRING.fullmatch(value.strip())):
        amount, raw = float(match.group(1).replace(",", "")), value
    else:
        return None
    if not math.isfinite(amount) or amount <= 0:
        return None
    return Price(low=amount, high=amount, raw=raw, listed_year=LISTED_YEAR[_CATALOG])


def _text(value: object) -> str | None:
    """Cleaned text with HTML tags turned into spaces (a few 2023 fields hold `<br>` and such)."""
    if not isinstance(value, str):
        return None
    return clean_text(_TAGS.sub(" ", value))


def _brand(value: object) -> str | None:
    """The 2023 `store` as a brand: cleaned, Amazon's grocery byline dropped (`_BYLINE`), and the
    placeholder "Unknown" treated as missing (decision F23: a missing brand is "unknown")."""
    if isinstance(value, str) and (byline := _BYLINE.match(value)):
        value = value[byline.end() :]
    brand = _text(value)
    return None if brand is None or brand.casefold() == "unknown" else brand


def _join(items: object, separator: str) -> str | None:
    if not isinstance(items, list):
        return None
    pieces = [piece for piece in (_text(item) for item in items) if piece]
    return separator.join(pieces) or None


def _detail_text(key: str, value: Any) -> str | None:
    if isinstance(value, dict):  # Best Sellers Rank: {"Toys & Games": 123, ...}
        ranks = [f"#{rank:,} in {name}" for name, rank in value.items() if isinstance(rank, int)]
        text = "; ".join(ranks) if ranks else None
    else:
        text = _text(value if isinstance(value, str) else None)
    key = clean_text(key)
    return f"{key}: {text}" if key and text else None


def _specs(details: object) -> str | None:
    if not isinstance(details, dict):
        return None
    lines = [_detail_text(str(key), value) for key, value in details.items()]
    return " | ".join(line for line in lines if line) or None


def _categories(item: dict[str, Any]) -> list[str]:
    """The record's own category list, cleaned (empty when it has none), with no level that names
    Amazon (`clean_category_path`)."""
    categories = item.get("categories")
    if not isinstance(categories, list):
        return []
    return clean_category_path([c for c in (_text(c) for c in categories) if c])


def _department_names(
    items: Iterable[dict[str, Any]], departments: Mapping[str, str]
) -> dict[str, str]:
    """The top-level category name to give a record that has no category list, per department.

    It is the most common top-level name among the categorized records of the same manifest
    department (ties go to the alphabetically first), so a fallback path reads like its neighbours
    and category counts never show one department under two names. A name containing "Amazon" is
    never chosen (shoppers see these names); the three departments with no categorized record at
    all use `_FALLBACK_NAMES`.
    """
    counts: dict[str, Counter[str]] = {}
    for item in items:
        department = departments.get(item.get("parent_asin"))
        path = _categories(item)
        if department and path and "amazon" not in path[0].casefold():
            counts.setdefault(department, Counter())[path[0]] += 1
    names = {
        department: min(counter, key=lambda name: (-counter[name], name))
        for department, counter in counts.items()
    }
    return {**_FALLBACK_NAMES, **names}


def _age(details: object) -> tuple[Any, str | None]:
    if not isinstance(details, dict):
        return None, None
    contradictory = None
    for key in _AGE_KEYS:
        age, bad = parse_age_text(details.get(key))
        if age is not None:
            return age, None
        contradictory = contradictory or bad
    return None, contradictory


def _description(item: dict[str, Any], title: str) -> str | None:
    description = _join(item.get("description"), " ")
    if description is not None and description.casefold() == title.casefold():
        return None  # the listing just repeats its title
    return description


def _rating(value: object) -> float | None:
    """`average_rating` when it is a number from 0 to 5, else None (the contract's range)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) and 0 <= value <= 5 else None


def _count(value: object) -> int | None:
    """`rating_number` when it is a non-negative whole number, else None."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _record(
    item: dict[str, Any], product_id: str, photo: str | None, fallback_name: str | None
) -> ProductRecord | None:
    title = _text(item.get("title"))
    if title is None:
        return None
    age, contradictory_age = _age(item.get("details"))
    extras: dict[str, Any] = {}
    if (main_category := _text(item.get("main_category"))) is not None:
        extras["main_category"] = main_category
    if (subtitle := _text(item.get("subtitle"))) is not None:
        extras["subtitle"] = subtitle
    if contradictory_age is not None:
        extras["age_raw"] = contradictory_age
    rating, count = _rating(item.get("average_rating")), _count(item.get("rating_number"))
    return ProductRecord(
        id=product_id,
        catalog=_CATALOG,
        title=title,
        category_path=_categories(item) or ([fallback_name] if fallback_name else []),
        price=parse_price(item.get("price")),
        age=age,
        brand=_brand(item.get("store")),
        rating=rating if count is not None else None,  # a rating needs its count
        rating_count=count,
        about=_join(item.get("features"), " | "),
        specs=_specs(item.get("details")),
        description=_description(item, title),
        main_image_url=photo,
        source_url=None,  # the raw records have none; see `product_page_url`
        extras=extras,
    )


def build_extended_records(raw: Iterable[dict], manifest: pd.DataFrame) -> list[ProductRecord]:
    """The selected 2023 raw records as extended-2023 records, one per manifest product: prices
    as 2023 listings, `rating`/`rating_count` from `average_rating`/`rating_number`, `brand` from
    `store`, the main photo from the manifest (F19). Never modifies its inputs.

    Acceptance test: tests/acceptance/catalogs/test_records.py.
    """
    photos: dict[str, str | None] = {
        str(product_id): url if isinstance(url, str) and url.strip() else None
        for product_id, url in zip(manifest["product_id"], manifest["main_image_url"], strict=True)
    }
    departments: dict[str, str] = {}
    if "department" in manifest.columns:
        departments = {
            str(product_id): str(department)
            for product_id, department in zip(
                manifest["product_id"], manifest["department"], strict=True
            )
        }
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        product_id = item.get("parent_asin")
        if product_id not in photos or product_id in seen:
            continue  # not selected, or a repeat (the first one is kept)
        seen.add(product_id)
        selected.append(item)
    names = _department_names(selected, departments)
    records: list[ProductRecord] = []
    for item in selected:
        product_id = item["parent_asin"]
        fallback = names.get(departments.get(product_id, ""))
        if (record := _record(item, product_id, photos[product_id], fallback)) is not None:
            records.append(record)
    return records
