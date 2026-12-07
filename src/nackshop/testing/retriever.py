"""`FixtureRetriever`: an in-memory `Retriever` for seats that need one before the real one exists
(Prices & Partners, the agent). Keyword matching only; no embeddings, no database."""

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.products import ProductRecord
from nackshop.contracts.retrieval import (
    FacetCount,
    FacetRequest,
    Hit,
    SearchFilters,
    SearchRequest,
)

# The facet value of a product that lacks the field (no color row, no brand, no price, no
# category at that level), so every facet counts each matching product exactly once.
UNKNOWN = "unknown"

# Price bands for the `price_band` facet, on `price.low`: (lower bound inclusive, upper bound
# exclusive or None, label).
PRICE_BANDS: tuple[tuple[float, float | None, str], ...] = (
    (0, 10, "under $10"),
    (10, 25, "$10-$25"),
    (25, 50, "$25-$50"),
    (50, 100, "$50-$100"),
    (100, 250, "$100-$250"),
    (250, None, "$250 and up"),
)

# Added to the score of a product whose photo is exactly the searched image, so it comes first.
IMAGE_MATCH_SCORE = 1000.0

_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


class FixtureRetriever:
    """The `Retriever` contract over records held in memory.

    Search:
    - **Text:** case-insensitive word overlap with the title and the category path. A word is a
      run of letters and digits; the score is the number of distinct query words found.
    - **Image:** `request.image` equal, byte for byte, to a product's photo in `images` adds
      IMAGE_MATCH_SCORE. There is no similarity beyond that: other photos match nothing.
    - Products scoring 0 are not hits.

    Filters (the rules the real retriever follows too):
    - `catalogs`: the record's catalog is in the list.
    - `category_prefix`: the category path starts with the given list (exact strings).
    - `price_max` / `price_min` match ranges by overlap: `price_max` keeps a product if
      `price.low <= price_max`; `price_min` keeps it if `price.high >= price_min`. A product
      with no price fails any price filter.
    - `colors`: the product's primary or secondary color (from `colors`) is in the list. An
      empty list is no filter; a product with no color row fails a color filter.
    - `age_months`: the age range contains it (an open bound is open); no age fails.
    - `min_rating`: `rating >= min_rating`; no rating fails.

    Sorts (`k` is applied after sorting all matches):
    - `relevance`: score descending, ties by product ID.
    - `price_asc` / `price_desc`: `price.low` ascending / descending; unpriced products last;
      ties by relevance.
    - `rating`: rating descending; unrated products last; ties by relevance.

    `facets` counts the products matching the filters (and the text, when given) by one field,
    each product exactly once: `category` is the level right below `category_prefix` (the top
    level without one), `color` the primary color, `brand` the brand, `price_band` the band of
    `price.low` (PRICE_BANDS); a missing value counts as UNKNOWN. Sorted by count descending,
    then value.

    `get_products` returns copies of the records asked for, in the order asked; unknown IDs are
    dropped.
    """

    def __init__(
        self,
        records: Sequence[ProductRecord],
        colors: Iterable[ColorRecord] = (),
        images: Mapping[str, bytes] | None = None,
    ):
        self._records: dict[str, ProductRecord] = {}
        for record in records:
            if record.id in self._records:
                raise ValueError(f"duplicate product ID in FixtureRetriever records: {record.id}")
            self._records[record.id] = record.model_copy(deep=True)
        self._colors: dict[str, ColorRecord] = {}
        for color in colors:
            if color.product_id in self._colors:
                raise ValueError(
                    f"duplicate product ID in FixtureRetriever colors: {color.product_id}"
                )
            self._colors[color.product_id] = color
        self._images: dict[str, bytes] = {pid: bytes(data) for pid, data in (images or {}).items()}
        self._words = {
            pid: _words(" ".join([record.title, *record.category_path]))
            for pid, record in self._records.items()
        }

    # --- Retriever ---------------------------------------------------------------------------

    def search(self, request: SearchRequest) -> list[Hit]:
        scored = [
            (self._score(record, request.text, request.image), record)
            for record in self._filtered(request.filters)
        ]
        scored = [(score, record) for score, record in scored if score > 0]
        scored.sort(key=lambda item: self._sort_key(item, request.sort))
        return [self._hit(record, score) for score, record in scored[: request.k]]

    def facets(self, request: FacetRequest) -> list[FacetCount]:
        matching = [
            record
            for record in self._filtered(request.filters)
            if not (request.text and request.text.strip())
            or self._score(record, request.text, None) > 0
        ]
        prefix = request.filters.category_prefix or []
        counts = Counter(self._facet_value(record, request.field, prefix) for record in matching)
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return [FacetCount(value=value, count=count) for value, count in ordered]

    def get_products(self, ids: list[str]) -> list[ProductRecord]:
        return [self._records[pid].model_copy(deep=True) for pid in ids if pid in self._records]

    # --- helpers -----------------------------------------------------------------------------

    def _filtered(self, filters: SearchFilters) -> list[ProductRecord]:
        return [record for record in self._records.values() if self._passes(record, filters)]

    def _passes(self, record: ProductRecord, filters: SearchFilters) -> bool:
        if record.catalog not in filters.catalogs:
            return False
        prefix = filters.category_prefix
        if prefix and record.category_path[: len(prefix)] != prefix:
            return False
        if filters.price_max is not None or filters.price_min is not None:
            if record.price is None:
                return False
            if filters.price_max is not None and record.price.low > filters.price_max:
                return False
            if filters.price_min is not None and record.price.high < filters.price_min:
                return False
        if filters.colors:
            color = self._colors.get(record.id)
            named = {color.color_primary, color.color_secondary} - {None} if color else set()
            if not named & set(filters.colors):
                return False
        if filters.age_months is not None:
            age = record.age
            if age is None:
                return False
            if age.min_months is not None and filters.age_months < age.min_months:
                return False
            if age.max_months is not None and filters.age_months > age.max_months:
                return False
        if filters.min_rating is not None:
            if record.rating is None or record.rating < filters.min_rating:
                return False
        return True

    def _score(self, record: ProductRecord, text: str | None, image: bytes | None) -> float:
        score = float(len(_words(text) & self._words[record.id])) if text else 0.0
        if image and self._images.get(record.id) == image:
            score += IMAGE_MATCH_SCORE
        return score

    @staticmethod
    def _sort_key(item: tuple[float, ProductRecord], sort: str) -> tuple:
        score, record = item
        relevance = (-score, record.id)
        if sort == "price_asc":
            missing = record.price is None
            return (missing, 0.0 if missing else record.price.low, *relevance)
        if sort == "price_desc":
            missing = record.price is None
            return (missing, 0.0 if missing else -record.price.low, *relevance)
        if sort == "rating":
            missing = record.rating is None
            return (missing, 0.0 if missing else -record.rating, *relevance)
        return relevance

    def _hit(self, record: ProductRecord, score: float) -> Hit:
        color = self._colors.get(record.id)
        return Hit(
            product_id=record.id,
            catalog=record.catalog,
            score=score,
            title=record.title,
            price=record.price.model_copy() if record.price else None,
            category_path=list(record.category_path),
            color_primary=color.color_primary if color else None,
            color_secondary=color.color_secondary if color else None,
            main_image_url=record.main_image_url,
            rating=record.rating,
            rating_count=record.rating_count,
        )

    def _facet_value(self, record: ProductRecord, field: str, prefix: list[str]) -> str:
        if field == "category":
            level = len(prefix)
            path = record.category_path
            return path[level] if len(path) > level else UNKNOWN
        if field == "color":
            color = self._colors.get(record.id)
            return color.color_primary if color and color.color_primary else UNKNOWN
        if field == "brand":
            return record.brand if record.brand else UNKNOWN
        if field == "price_band":
            return _price_band(record.price.low) if record.price else UNKNOWN
        raise ValueError(f"unknown facet field: {field!r}")


def _price_band(price: float) -> str:
    for low, high, label in PRICE_BANDS:
        if price >= low and (high is None or price < high):
            return label
    return UNKNOWN  # not reachable: prices are positive
