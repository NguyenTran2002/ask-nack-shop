"""What `build_index` writes and `AtlasRetriever` reads: collection and index names, the stored
shape of a product, 8-bit vectors, and the filter rules (decision F23) as MongoDB filters.

One database per catalog. Two collections in each:

- `products`: one document per product, `_id` the product ID. `record` is the full
  `ProductRecord` (dumped, so `get_products` round-trips it without an `_id` to drop); the color
  row is flattened to `color_primary` and `color_secondary`; `brand` is copied for the brand facet;
  and the filter fields below are copied beside them. The text that was embedded is not stored
  (the keyword index reads `KEYWORD_PATHS` inside `record`).
- `vectors`: one document per vector, `_id` `"<product_id>:text"` or `"<product_id>:image"`
  (a product without a photo has only its text vector), carrying `product_id`, the packed 8-bit
  `embedding` and the same filter fields, so a vector search filters before it ranks.

The layout is small on purpose: the 2023 catalog (75,000 products, about 150,000 vectors) has to
fit the free tier's 350 MB budget at 512 dimensions (`reports/retrieval/size-2023.md`).

Filter fields, written only when the product has the value. A missing field fails a filter on
it, which is exactly the F23 rule for "no price" and "no rating"; an age filter instead keeps a
product with no `age_min` (its listing states no age: "not stated" is not "doesn't match"):

- `price_low`, `price_high`: from `price`.
- `age_min`, `age_max`: the age range in months; an open bound is stored as 0 or `AGE_OPEN_MAX`.
- `rating`.
- `colors`: the primary and the secondary color (an empty list when there is no usable color).
- `category_prefixes`: a number for every prefix of the category path (`category_key`), so a
  `category_prefix` filter is one equality and the strings are not copied onto every vector.
"""

import hashlib
from typing import Any

import numpy as np
from bson.binary import Binary, BinaryVectorDtype

from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.products import ProductRecord
from nackshop.contracts.retrieval import SearchFilters

PRODUCTS = "products"
VECTORS = "vectors"
VECTOR_INDEX = "vector"
KEYWORD_INDEX = "keyword"

PATH_SEP = "\x1f"  # between category levels; cannot occur in a category name
AGE_OPEN_MAX = 10_000  # months; stands in for "and up"

# The filter fields copied from a product onto its vectors.
FILTER_FIELDS: tuple[str, ...] = (
    "price_low",
    "price_high",
    "age_min",
    "age_max",
    "rating",
    "colors",
    "category_prefixes",
)

# What the keyword index reads (it serves the facet `text`): the paths inside a `products`
# document. `brand` is always indexed too. The text is read where it already is, not copied.
# `record.about` is left out on purpose: indexing it would take about 100 MB more for the 2023
# catalog (`reports/retrieval/size-2023.md`). Add it back for a catalog that has room.
KEYWORD_PATHS: tuple[str, ...] = ("record.title", "record.category_path")

UNKNOWN = "unknown"

# `price_band` facet bands, on `price.low`: (lower bound inclusive, label). A band runs to the
# next band's lower bound; the last one has no upper bound.
PRICE_BANDS: tuple[tuple[float, str], ...] = (
    (0, "under $10"),
    (10, "$10-$25"),
    (25, "$25-$50"),
    (50, "$50-$100"),
    (100, "$100-$250"),
    (250, "$250 and up"),
)


def quantize(vector: list[float]) -> Binary:
    """Pack a float vector as 8-bit (BSON int8 vector). The vector is scaled so its largest
    component is 127: cosine similarity ignores scale, so the direction is kept. Documents and
    queries must both go through this, because an int8 index answers only an int8 query."""
    values = np.asarray(vector, dtype=np.float64)
    peak = float(np.max(np.abs(values))) if values.size else 0.0
    scaled = np.zeros(values.shape, dtype=np.int8) if peak == 0 else np.round(values / peak * 127)
    return Binary.from_vector(scaled.astype(np.int8).tolist(), BinaryVectorDtype.INT8)


def keyword_mapping() -> dict[str, Any]:
    """The `fields` of the keyword search index: the `KEYWORD_PATHS` (nested under `record`) and
    `brand`, as strings."""
    inner = {path.split(".", 1)[1]: {"type": "string"} for path in KEYWORD_PATHS}
    return {
        "record": {"type": "document", "dynamic": False, "fields": inner},
        "brand": {"type": "string"},
    }


def category_key(path: list[str]) -> int:
    """A stable 63-bit number for a category path (a prefix of some product's path). Two different
    paths colliding has a chance of about one in 10^11 even with a million distinct paths."""
    digest = hashlib.blake2b(PATH_SEP.join(path).encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big") & (2**63 - 1)


def category_prefixes(path: list[str]) -> list[int]:
    """The `category_key` of every prefix of a category path."""
    return [category_key(path[: depth + 1]) for depth in range(len(path))]


def filter_fields(record: ProductRecord, color: ColorRecord | None) -> dict[str, Any]:
    """The filter fields of one product (see the module docstring)."""
    named = (color.color_primary, color.color_secondary) if color is not None else ()
    fields: dict[str, Any] = {
        "colors": [value for value in named if value is not None],
        "category_prefixes": category_prefixes(record.category_path),
    }
    if record.price is not None:
        fields["price_low"] = record.price.low
        fields["price_high"] = record.price.high
    if record.age is not None:
        fields["age_min"] = record.age.min_months if record.age.min_months is not None else 0
        fields["age_max"] = (
            record.age.max_months if record.age.max_months is not None else AGE_OPEN_MAX
        )
    if record.rating is not None:
        fields["rating"] = record.rating
    return fields


def product_document(record: ProductRecord, color: ColorRecord | None) -> dict[str, Any]:
    """The `products` collection document for one product."""
    doc: dict[str, Any] = {
        "_id": record.id,
        "record": record.model_dump(mode="python"),
        "color_primary": color.color_primary if color else None,
        "color_secondary": color.color_secondary if color else None,
    }
    if record.brand:
        doc["brand"] = record.brand
    return doc | filter_fields(record, color)


def vector_document(
    record: ProductRecord, color: ColorRecord | None, kind: str, vector: list[float]
) -> dict[str, Any]:
    """The `vectors` collection document for one product's `text` or `image` vector."""
    return {
        "_id": f"{record.id}:{kind}",
        "product_id": record.id,
        "embedding": quantize(vector),
        **filter_fields(record, color),
    }


def mongo_filter(filters: SearchFilters) -> dict[str, Any]:
    """The F23 filter rules (except `catalogs`, which picks the database) as a MongoDB filter over
    the filter fields. Valid both as a `$vectorSearch` filter and as a `find` filter (the
    vector-search filter takes `$and`, `$or` and `$exists`). Empty when nothing narrows the
    search."""
    clauses: list[dict[str, Any]] = []
    if filters.category_prefix:
        clauses.append({"category_prefixes": category_key(filters.category_prefix)})
    if filters.price_max is not None:  # the range's low end is at or below the maximum
        clauses.append({"price_low": {"$lte": filters.price_max}})
    if filters.price_min is not None:  # the range's high end is at or above the minimum
        clauses.append({"price_high": {"$gte": filters.price_min}})
    if filters.colors:
        clauses.append({"colors": {"$in": list(filters.colors)}})
    if filters.age_months is not None:  # the range holds the age, or no age is stated
        within = [
            {"age_min": {"$lte": filters.age_months}},
            {"age_max": {"$gte": filters.age_months}},
        ]
        clauses.append({"$or": [{"$and": within}, {"age_min": {"$exists": False}}]})
    if filters.min_rating is not None:
        clauses.append({"rating": {"$gte": filters.min_rating}})
    if not clauses:
        return {}
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def price_band(price_low: float) -> str:
    """The `price_band` facet value of a price."""
    label = PRICE_BANDS[0][1]
    for lower, name in PRICE_BANDS:
        if price_low >= lower:
            label = name
    return label
