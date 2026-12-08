"""Product cards, built in code (design Section 7): every card's title, price, listing year,
photo and colors come from a search hit, a product record plus its color row, or a signed partner
report's record, never from the model. Each citation and each cart line carries one.

A partner card shows its product's lowest new USD offer, or no price at all: never a used,
refurbished or foreign-currency price. Colors are a model's judgment from the photo
(`COLOR_PROVENANCE`); the UI labels them so.

`ColorTable` holds the model-derived colors a `get_products` record lacks (a search hit carries
its own).
"""

import json
import logging
import threading
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Self

from pydantic import ValidationError

from nackshop.contracts.cards import ProductCard
from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.partners import PartnerOffer, PartnerProduct
from nackshop.contracts.products import LISTED_YEAR, Price, ProductRecord
from nackshop.contracts.retrieval import Hit

log = logging.getLogger(__name__)


def _price_fields(price: Price | None) -> dict[str, float | str | None]:
    if price is None:
        return {"price_low": None, "price_high": None, "price_raw": None}
    return {"price_low": price.low, "price_high": price.high, "price_raw": price.raw}


def card_from_hit(hit: Hit) -> ProductCard:
    """A search hit's card: its price (a range stays a range), photo and colors."""
    return ProductCard(
        product_id=hit.product_id,
        source=hit.catalog,
        title=hit.title,
        **_price_fields(hit.price),
        listed_year=LISTED_YEAR[hit.catalog],
        image_url=hit.main_image_url,
        color_primary=hit.color_primary,
        color_secondary=hit.color_secondary,
    )


def card_from_record(record: ProductRecord, color: ColorRecord | None) -> ProductCard:
    """A product record's card, its colors from `color` (the record's row in the color table, or
    None when it has none)."""
    if color is not None and color.product_id != record.id:
        raise ValueError(f"the color row of {color.product_id} is not {record.id}'s")
    return ProductCard(
        product_id=record.id,
        source=record.catalog,
        title=record.title,
        **_price_fields(record.price),
        listed_year=LISTED_YEAR[record.catalog],
        image_url=record.main_image_url,
        color_primary=color.color_primary if color else None,
        color_secondary=color.color_secondary if color else None,
    )


def lowest_new_usd_offer(product: PartnerProduct) -> PartnerOffer | None:
    """The cheapest offer that is new and in US dollars (the first one on a tie), or None."""
    offers = [o for o in product.offers if o.condition == "new" and o.currency == "USD"]
    return min(offers, key=lambda o: o.price) if offers else None


def card_from_partner(product: PartnerProduct) -> ProductCard:
    """A partner product's card: price, merchant, condition and inferred fields from its lowest new
    USD offer; with none, the card has no price, merchant or condition. No listing year: a
    partner price is today's."""
    best = lowest_new_usd_offer(product)
    return ProductCard(
        product_id=product.partner_id,
        source="partner",
        title=product.title,
        price_low=best.price if best else None,
        price_high=best.price if best else None,
        image_url=product.image_url,
        merchant=best.merchant if best else None,
        offer_count=len(product.offers),
        condition=best.condition if best else None,
        inferred_fields=list(best.inferred_fields) if best else [],
    )


# --- the color table ---------------------------------------------------------------------------


class ColorTable:
    """Color rows by product ID. Rows are kept as their raw JSON lines and parsed on each `get`:
    both committed manifests together are about 15 MB and 85,000 rows, cheap as strings where
    85,000 parsed models would not be. `get` never raises: a row that is not a `ColorRecord` is
    logged and read as no row."""

    def __init__(self, *, rows: dict[str, str] | None = None, paths: Sequence[Path] = ()) -> None:
        self._rows = rows
        self._paths = tuple(paths)
        self._lock = threading.Lock()

    @classmethod
    def from_records(cls, records: Iterable[ColorRecord]) -> Self:
        return cls(rows={record.product_id: record.model_dump_json() for record in records})

    @classmethod
    def from_files(cls, paths: Sequence[Path]) -> Self:
        """A table over JSON-lines files, read on the first `get` (once, under a lock), so the
        process starts without them. A missing file is a warning, not an error; a later file's
        row wins over an earlier one's."""
        return cls(paths=paths)

    def get(self, product_id: str) -> ColorRecord | None:
        line = self._loaded().get(product_id)
        if line is None:
            return None
        try:
            return ColorRecord.model_validate_json(line)
        except ValidationError:
            log.warning("the color row of %s is not a valid ColorRecord", product_id)
            return None

    def _loaded(self) -> dict[str, str]:
        rows = self._rows
        if rows is None:
            with self._lock:
                if self._rows is None:
                    self._rows = _read_color_rows(self._paths)
                rows = self._rows
        return rows


def _read_color_rows(paths: Sequence[Path]) -> dict[str, str]:
    """Each file's lines keyed by their `product_id`, in file order. Missing or unreadable files
    and lines without a product ID are skipped with a warning."""
    rows: dict[str, str] = {}
    for path in paths:
        if not path.exists():
            log.warning("color table %s not found: its products' cards carry no colors", path)
            continue
        skipped = 0
        try:
            with path.open(encoding="utf-8") as handle:
                for raw in handle:
                    line = raw.strip()
                    if not line:
                        continue
                    product_id = _product_id(line)
                    if product_id is None:
                        skipped += 1
                    else:
                        rows[product_id] = line
        except (OSError, UnicodeDecodeError) as error:
            log.warning("color table %s could not be read: %s", path, error)
            continue
        if skipped:
            log.warning("color table %s: skipped %d unreadable lines", path, skipped)
    log.info("color tables loaded: %d rows from %d files", len(rows), len(paths))
    return rows


def _product_id(line: str) -> str | None:
    try:
        value = json.loads(line)
    except (ValueError, RecursionError):
        return None
    product_id = value.get("product_id") if isinstance(value, dict) else None
    return product_id if isinstance(product_id, str) and product_id else None
