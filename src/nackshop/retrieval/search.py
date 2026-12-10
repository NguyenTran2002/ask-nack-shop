"""The retrieval layer over Atlas: the agent's store tools (Retrieval seat).

Search design (the parts the contract leaves to this seat, F23):

- **Relevance.** A text query is embedded as a query and a shopper's photo as an image; each is
  compared with *every* vector of a product (its document and its photo, one shared space), and
  the product scores its best match. With both a text and a photo the two scores add. The filters
  go inside the vector search, so they narrow the candidates before ranking. Scores are cosine
  similarity mapped to (0, 1] by Atlas, so a hit's score is only comparable within one result.
- **Relevance floor (optional).** With `floors` set, a search drops products that match too weakly
  and may return nothing, so the agent can say the catalog has nothing that fits and move on to the
  2023 range or a partner. Without `floors` a search always returns the best `k` it can find. A
  floor depends on the embedder, its dimension and the document layout, so each is measured
  (`reports/retrieval/cutoff.md`); `VOYAGE_512_FLOORS` is the one measured for production. A floor
  is on Atlas's score for one query vector, (1 + cosine) / 2. With a text and a photo, a product
  stays when its scores clear their floors on average (the margins `score - floor` sum to at
  least zero).
- **Sorts.** `relevance` takes the best `k`. `price_asc`, `price_desc` and `rating` first take the
  `POOL` most relevant products (and, with `Floors.sorted_within`, only those close in score to
  the best one), then order that pool as F23 says (ties by product ID, missing values last) and
  keep `k`: the cheapest of the most relevant, never the cheapest in the store.
- **Facets** describe the filtered catalog, not one search: plain aggregations over the products
  that pass the filters (and, when `text` is given, match it by keyword), so they stay exact
  whatever the ranking does.
- **Keyword search** (`schema.KEYWORD_INDEX`) is used for facet text. Using it to help rank
  names and model numbers is for the evaluation to decide.
"""

import logging
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pymongo.collection import Collection
from pymongo.database import Database

from nackshop.contracts.products import Catalog, ProductRecord
from nackshop.contracts.retrieval import (
    Embedder,
    FacetCount,
    FacetRequest,
    Hit,
    SearchFilters,
    SearchRequest,
)
from nackshop.retrieval import schema
from nackshop.retrieval.schema import (
    KEYWORD_INDEX,
    PRICE_BANDS,
    PRODUCTS,
    UNKNOWN,
    VECTOR_INDEX,
    VECTORS,
    mongo_filter,
    quantize,
)

log = logging.getLogger(__name__)

POOL = 100  # products a sorted search orders before keeping `k`
VECTOR_LIMIT = 2 * POOL  # a product has up to two vectors
NUM_CANDIDATES = 2000  # nearest-neighbour candidates Atlas examines per vector query

_BAND_NAMES = {float(lower): name for lower, name in PRICE_BANDS}
_BAND_BOUNDARIES = [*(float(lower) for lower, _ in PRICE_BANDS), 1e15]


@dataclass(frozen=True)
class Floors:
    """How weak a match may be and still be returned.

    `text` and `photo` are the lowest score of a product for a text query and for a photo query
    (None: no floor for that kind). `sorted_within` applies only to a search sorted by price or
    rating: it keeps the products whose score is within that much of the best one's (None: no
    limit), because "cheapest" should mean the cheapest of the good matches, not of everything
    above the floor. With a text and a photo the limit counts once per query."""

    text: float | None = None
    photo: float | None = None
    sorted_within: float | None = None


# Measured on the 2020 catalog with Voyage `voyage-multimodal-3.5` at 512 dimensions and the
# default document layout (`reports/retrieval/cutoff.md`): 99.7% of in-catalog queries keep a
# result and Recall@10 falls by 0.2 to 0.3 points. `sorted_within` is from the sorted-search study
# (same report): at 0.05 the results of a price or rating sort fit the request as often as the
# relevance order's do. Measure again if the model, the dimension or the fields change.
VOYAGE_512_FLOORS = Floors(text=0.72, photo=0.72, sorted_within=0.05)


class AtlasRetriever:
    """The `Retriever` contract over the databases `build_index` loaded, one per catalog. Filters,
    sorts and facets follow F23 (`nackshop.testing.retriever.FixtureRetriever`); a search over
    both catalogs ranks their hits together; `get_products` keeps the order asked and drops
    unknown IDs.

    Acceptance test: tests/acceptance/retrieval/test_index_and_search.py (`make test-atlas`).
    """

    def __init__(
        self, dbs: Mapping[Catalog, Database], embedder: Embedder, *, floors: Floors | None = None
    ):
        self._dbs: dict[Catalog, Database] = dict(dbs)
        self._embedder = embedder
        self._floors = floors or Floors()

    # --- Retriever ---------------------------------------------------------------------------

    def search(self, request: SearchRequest) -> list[Hit]:
        queries: list[tuple[Any, float | None]] = []  # a query vector and its floor
        if request.text and request.text.strip():
            queries.append((quantize(self._embedder.embed_query(request.text)), self._floors.text))
        if request.image:
            vector = self._embedder.embed_images([request.image])[0]
            queries.append((quantize(vector), self._floors.photo))
        query_filter = mongo_filter(request.filters)

        scores: dict[tuple[Catalog, str], float] = {}
        margins: dict[tuple[Catalog, str], float] = {}  # how far the scores clear their floors
        for catalog in self._catalogs(request.filters):
            vectors = self._dbs[catalog][VECTORS]
            for query, floor in queries:
                for product_id, score in self._nearest(vectors, query, query_filter).items():
                    key = (catalog, product_id)
                    scores[key] = scores.get(key, 0.0) + score
                    margins[key] = margins.get(key, 0.0) + (0.0 if floor is None else score - floor)
        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0][1]))
        pool = [item for item in ranked if margins[item[0]] >= 0]
        within = self._floors.sorted_within
        if request.sort != "relevance" and within is not None and pool:
            lowest = pool[0][1] - within * len(queries)
            pool = [item for item in pool if item[1] >= lowest]
        pool = pool[:POOL]

        hits = self._hits(pool)
        hits.sort(key=lambda hit: _sort_key(hit, request.sort))
        return hits[: request.k]

    def facets(self, request: FacetRequest) -> list[FacetCount]:
        query_filter = mongo_filter(request.filters)
        text = request.text.strip() if request.text else ""
        counts: Counter[str] = Counter()
        for catalog in self._catalogs(request.filters):
            products = self._dbs[catalog][PRODUCTS]
            prefix = request.filters.category_prefix or []
            pipeline = [
                *self._matching_stages(text, query_filter),
                *_facet_stages(request.field, len(prefix)),
            ]
            for row in products.aggregate(pipeline):
                counts[_facet_value(request.field, row["_id"])] += row["count"]
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return [FacetCount(value=value, count=count) for value, count in ordered]

    def get_products(self, ids: list[str]) -> list[ProductRecord]:
        found: dict[str, ProductRecord] = {}
        for db in self._dbs.values():
            for doc in db[PRODUCTS].find({"_id": {"$in": list(ids)}}, {"record": 1}):
                found.setdefault(doc["_id"], ProductRecord.model_validate(doc["record"]))
        return [found[pid].model_copy(deep=True) for pid in ids if pid in found]

    # --- helpers -----------------------------------------------------------------------------

    def _catalogs(self, filters: SearchFilters) -> list[Catalog]:
        """The catalogs the filters ask for that this retriever has a database for."""
        return [catalog for catalog in self._dbs if catalog in filters.catalogs]

    @staticmethod
    def _nearest(vectors: Collection, query: Any, query_filter: dict) -> dict[str, float]:
        """The best score of each product among the vectors nearest to `query` that pass the
        filter."""
        stage: dict[str, Any] = {
            "index": VECTOR_INDEX,
            "path": "embedding",
            "queryVector": query,
            "numCandidates": NUM_CANDIDATES,
            "limit": VECTOR_LIMIT,
        }
        if query_filter:
            stage["filter"] = query_filter
        pipeline = [
            {"$vectorSearch": stage},
            {"$project": {"_id": 0, "product_id": 1, "score": {"$meta": "vectorSearchScore"}}},
        ]
        best: dict[str, float] = {}
        for row in vectors.aggregate(pipeline):
            best[row["product_id"]] = max(best.get(row["product_id"], 0.0), float(row["score"]))
        return best

    @staticmethod
    def _matching_stages(text: str, query_filter: dict) -> list[dict[str, Any]]:
        """The first pipeline stages of a facet count: the products that match `text` by keyword
        (any of its words, in the title, category path or brand), then the filters. One pipeline
        with no limit, so the counts cover every match however many there are."""
        stages: list[dict[str, Any]] = []
        if text:
            stages.append(
                {
                    "$search": {
                        "index": KEYWORD_INDEX,
                        "text": {"query": text, "path": list(schema.KEYWORD_PATHS)},
                    }
                }
            )
        if query_filter:
            stages.append({"$match": query_filter})
        return stages

    def _hits(self, pool: list[tuple[tuple[Catalog, str], float]]) -> list[Hit]:
        """Hits for the (catalog, product ID) pairs in `pool`, from the `products` collections. A
        product whose document is missing (the index is being rebuilt) is skipped with a warning."""
        wanted: dict[Catalog, list[str]] = {}
        for (catalog, product_id), _ in pool:
            wanted.setdefault(catalog, []).append(product_id)
        docs: dict[tuple[Catalog, str], dict] = {}
        for catalog, ids in wanted.items():
            projection = {"record": 1, "color_primary": 1, "color_secondary": 1}
            for doc in self._dbs[catalog][PRODUCTS].find({"_id": {"$in": ids}}, projection):
                docs[(catalog, doc["_id"])] = doc
        hits = []
        for key, score in pool:
            doc = docs.get(key)
            if doc is None:  # a vector whose product document is gone, as in a rebuild
                log.warning("search: product %s has a vector but no document; skipped", key[1])
                continue
            record = ProductRecord.model_validate(doc["record"])
            hits.append(
                Hit(
                    product_id=record.id,
                    catalog=record.catalog,
                    score=score,
                    title=record.title,
                    price=record.price,
                    category_path=record.category_path,
                    color_primary=doc.get("color_primary"),
                    color_secondary=doc.get("color_secondary"),
                    main_image_url=record.main_image_url,
                    rating=record.rating,
                    rating_count=record.rating_count,
                    age=record.age,
                )
            )
        return hits


def _sort_key(hit: Hit, sort: str) -> tuple:
    """Relevance: (-score, ID). The other sorts: (value missing, ±value, ID), so ties and missing
    values go by product ID, never by relevance (F23)."""
    if sort == "price_asc":
        missing = hit.price is None
        return (missing, 0.0 if missing else hit.price.low, hit.product_id)
    if sort == "price_desc":
        missing = hit.price is None
        return (missing, 0.0 if missing else -hit.price.low, hit.product_id)
    if sort == "rating":
        missing = hit.rating is None
        return (missing, 0.0 if missing else -hit.rating, hit.product_id)
    return (-hit.score, hit.product_id)


def _facet_stages(field: str, level: int) -> list[dict[str, Any]]:
    """Aggregation stages that count `field`'s values over the matched products, as rows
    `{_id: value, count: n}`."""
    count = {"count": {"$sum": 1}}
    if field == "category":
        value = {"$ifNull": [{"$arrayElemAt": ["$record.category_path", level]}, UNKNOWN]}
        return [{"$group": {"_id": value, **count}}]
    if field == "color":
        return [
            {"$unwind": {"path": "$colors", "preserveNullAndEmptyArrays": True}},
            {"$group": {"_id": {"$ifNull": ["$colors", UNKNOWN]}, **count}},
        ]
    if field == "brand":
        return [{"$group": {"_id": {"$ifNull": ["$brand", UNKNOWN]}, **count}}]
    if field == "price_band":
        return [
            {
                "$bucket": {
                    "groupBy": "$price_low",
                    "boundaries": _BAND_BOUNDARIES,
                    "default": UNKNOWN,
                    "output": count,
                }
            }
        ]
    raise ValueError(f"unknown facet field: {field!r}")


def _facet_value(field: str, raw: Any) -> str:
    """The facet value a result row stands for (a price band is named from its lower bound)."""
    if field == "price_band" and raw != UNKNOWN:
        return _BAND_NAMES[float(raw)]
    return str(raw)
