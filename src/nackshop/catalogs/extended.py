"""The extended range (2023): the selected raw records to product records (Catalogs seat).

Source: McAuley-Lab/Amazon-Reviews-2023 `meta_*` records (research use only). The rules are
mechanical, like the 2020 ones (reports/catalogs/2023-notes.md): nothing is rewritten by a model.
"""

import math
import re
from collections.abc import Iterable
from typing import Any

import pandas as pd

from nackshop.catalogs.cleaning import clean_text, parse_age_text
from nackshop.contracts.products import LISTED_YEAR, Price, ProductRecord

_CATALOG = "extended-2023"
_TAGS = re.compile(r"</?[A-Za-z][^>]*>")
# Detail keys that hold the manufacturer's recommended age, best first.
_AGE_KEYS = ("Manufacturer recommended age", "Our Recommended age")


def parse_price(value: object) -> Price | None:
    """A 2023 `price` (a JSON number, or a string holding one plain amount) as a 2023 listing, or
    None when there is no amount (missing, zero, negative, "None", ranges, anything else)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        amount, raw = float(value), f"${value:,.2f}"
    elif isinstance(value, str) and re.fullmatch(r"\$?\d[\d,]*(\.\d+)?", value.strip()):
        amount, raw = float(value.strip().removeprefix("$").replace(",", "")), value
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


def _category_path(item: dict[str, Any]) -> list[str]:
    categories = item.get("categories")
    path = [c for c in (_text(c) for c in categories) if c] if isinstance(categories, list) else []
    if not path and (main := _text(item.get("main_category"))):
        path = [main]  # 2,070 records have no category list: their department stands in
    return path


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


def _record(item: dict[str, Any], product_id: str, photo: str | None) -> ProductRecord | None:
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
        category_path=_category_path(item),
        price=parse_price(item.get("price")),
        age=age,
        brand=_text(item.get("store")),
        rating=rating if count is not None else None,  # a rating needs its count
        rating_count=count,
        about=_join(item.get("features"), " | "),
        specs=_specs(item.get("details")),
        description=_description(item, title),
        main_image_url=photo,
        source_url=f"https://www.amazon.com/dp/{product_id}",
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
    records: list[ProductRecord] = []
    seen: set[str] = set()
    for item in raw:
        product_id = item.get("parent_asin")
        if product_id not in photos or product_id in seen:
            continue  # not selected, or a repeat (the first one is kept)
        seen.add(product_id)
        if (record := _record(item, product_id, photos[product_id])) is not None:
            records.append(record)
    return records
