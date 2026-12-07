"""Local Atlas smoke test: the container `make up` starts can do what the catalogs need.

On a throwaway database: twenty products with 8-dimension vectors packed 8-bit (BSON int8
vectors, as on clusters A and B) and the filter fields `catalog`, `price_low`, `color_primary`;
a vector index with those filters and a keyword index on `title`, both queryable within a minute;
filtered vector queries return only the matching products, best first; a keyword query on a title
word puts that product first. The database is dropped at the end.

Skips with NEEDS ATLAS-LOCAL when the container isn't running (tests/conftest.py).
"""

import time
import uuid
from collections.abc import Callable, Iterator

import numpy as np
import pytest
from bson.binary import Binary, BinaryVectorDtype
from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.operations import SearchIndexModel

from nackshop.config import Settings

pytestmark = pytest.mark.atlas

DIMS = 8
INDEX_TIMEOUT_S = 60.0
VECTOR_INDEX = "vector"
KEYWORD_INDEX = "keyword"

# id, title, catalog, price_low (None: the listing has no price), color_primary
PRODUCTS = [
    ("p01", "Kaleidoscope Craft Kit for Kids", "project-2020", 8.99, "multicolor"),
    ("p02", "Sony WH-1000XM4 Wireless Headphones", "extended-2023", 278.0, "black"),
    ("p03", "Stainless Steel Water Bottle, 32 oz", "project-2020", 9.50, "silver"),
    ("p04", "Wooden Puzzle Box", "project-2020", 12.00, "brown"),
    ("p05", "Silicone Baking Mat Set", "extended-2023", 7.25, "red"),
    ("p06", "Ceramic Coffee Mug", "extended-2023", 10.00, "white"),
    ("p07", "Yoga Mat with Carry Strap", "extended-2023", 24.99, "purple"),
    ("p08", "LED Desk Lamp", "project-2020", 19.99, "black"),
    ("p09", "Plush Teddy Bear", "project-2020", 4.99, "brown"),
    ("p10", "Bluetooth Shower Speaker", "extended-2023", 15.49, "blue"),
    ("p11", "Glass Food Storage Containers", "extended-2023", 29.99, "clear"),
    ("p12", "Cotton Tote Bag", "project-2020", 6.00, "beige"),
    ("p13", "Wireless Charging Pad", "extended-2023", 9.99, "white"),
    ("p14", "Building Blocks, 100 Pieces", "project-2020", None, "multicolor"),
    ("p15", "Vintage Board Game Collection", "project-2020", None, "green"),
    ("p16", "Phone Case for iPhone 12", "extended-2023", 8.49, "blue"),
    ("p17", "Hiking Backpack 40L", "extended-2023", 54.00, "green"),
    ("p18", "Scented Soy Candle", "extended-2023", 3.75, "red"),
    ("p19", "Bamboo Cutting Board", "project-2020", 11.00, "green"),
    ("p20", "Sticky Notes, 12 Pads", "project-2020", 2.49, "yellow"),
]

_rng = np.random.default_rng(32027)
VECTORS = {pid: _rng.integers(-127, 128, DIMS, dtype=np.int8) for pid, *_ in PRODUCTS}
QUERY = _rng.integers(-127, 128, DIMS, dtype=np.int8)


def _packed(vector: np.ndarray) -> Binary:
    return Binary.from_vector(vector.tolist(), BinaryVectorDtype.INT8)


def wait_until_queryable(
    collection: Collection, name: str, timeout: float = INDEX_TIMEOUT_S
) -> float:
    """Poll until the search index `name` is queryable and return the seconds it took. Atlas
    Search and Vector Search indexes build asynchronously, after create_search_index returns."""
    start = time.monotonic()
    while True:
        index = next(iter(list(collection.list_search_indexes(name))), None)
        if index is not None and index.get("queryable"):
            return time.monotonic() - start
        status = index.get("status") if index else "not listed"
        if status == "FAILED":
            raise AssertionError(f"search index {name!r} failed: {index.get('message')}")
        if time.monotonic() - start > timeout:
            raise TimeoutError(f"search index {name!r} not queryable in {timeout:.0f} s: {status}")
        time.sleep(0.5)


@pytest.fixture(scope="module")
def products() -> Iterator[Collection]:
    client = MongoClient(Settings().local_mongo_uri, serverSelectionTimeoutMS=5000)
    db = client[f"nackshop_smoke_{uuid.uuid4().hex[:12]}"]
    try:
        collection = db["products"]
        docs = []
        for pid, title, catalog, price_low, color in PRODUCTS:
            doc = {"_id": pid, "title": title, "catalog": catalog, "color_primary": color}
            if price_low is not None:
                doc["price_low"] = price_low
            docs.append(doc | {"embedding": _packed(VECTORS[pid])})
        collection.insert_many(docs)
        vector_fields = [
            {"type": "vector", "path": "embedding", "numDimensions": DIMS, "similarity": "cosine"},
            *({"type": "filter", "path": f} for f in ("catalog", "price_low", "color_primary")),
        ]
        collection.create_search_indexes(
            [
                SearchIndexModel({"fields": vector_fields}, name=VECTOR_INDEX, type="vectorSearch"),
                SearchIndexModel(
                    {"mappings": {"dynamic": False, "fields": {"title": {"type": "string"}}}},
                    name=KEYWORD_INDEX,
                    type="search",
                ),
            ]
        )
        for name in (VECTOR_INDEX, KEYWORD_INDEX):
            wait_until_queryable(collection, name)
        yield collection
    finally:
        client.drop_database(db.name)
        client.close()


def _vector_search(collection: Collection, query_filter: dict) -> list[dict]:
    pipeline = [
        {
            "$vectorSearch": {
                "index": VECTOR_INDEX,
                "path": "embedding",
                # An int8 index answers only an int8 query: any other kind returns nothing.
                "queryVector": _packed(QUERY),
                "numCandidates": 100,
                "limit": len(PRODUCTS),
                "filter": query_filter,
            }
        },
        {"$project": {"embedding": 0, "score": {"$meta": "vectorSearchScore"}}},
    ]
    return list(collection.aggregate(pipeline))


def _ranked(keep: Callable[[str, str, float | None, str], bool]) -> list[str]:
    """The ids `keep` accepts, by cosine similarity to the query, best first."""

    def cosine(pid: str) -> float:
        a, b = VECTORS[pid].astype(float), QUERY.astype(float)
        return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))

    kept = [pid for pid, _, catalog, price, color in PRODUCTS if keep(catalog, color, price, pid)]
    return sorted(kept, key=cosine, reverse=True)


def _assert_best_first(hits: list[dict]) -> None:
    scores = [hit["score"] for hit in hits]
    assert scores == sorted(scores, reverse=True)
    assert all(0 < score <= 1 for score in scores)


def test_vector_search_filters_on_price_low_best_first(products):
    hits = _vector_search(products, {"price_low": {"$lt": 10}})

    # Nine of the twenty: not the 10.00 mug, not the two listings without a price.
    expected = _ranked(lambda catalog, color, price, pid: price is not None and price < 10)
    assert len(expected) == 9
    assert [hit["_id"] for hit in hits] == expected
    assert all(hit["price_low"] < 10 for hit in hits)
    _assert_best_first(hits)


def test_vector_search_filters_on_catalog_and_color(products):
    query_filter = {
        "$and": [{"catalog": "extended-2023"}, {"color_primary": {"$in": ["red", "blue"]}}]
    }
    hits = _vector_search(products, query_filter)

    expected = _ranked(
        lambda catalog, color, price, pid: catalog == "extended-2023" and color in ("red", "blue")
    )
    assert len(expected) == 4
    assert [hit["_id"] for hit in hits] == expected
    _assert_best_first(hits)


@pytest.mark.parametrize(("word", "pid"), [("kaleidoscope", "p01"), ("WH-1000XM4", "p02")])
def test_keyword_search_puts_the_title_match_first(products, word, pid):
    pipeline = [
        {"$search": {"index": KEYWORD_INDEX, "text": {"query": word, "path": "title"}}},
        {"$project": {"_id": 1, "score": {"$meta": "searchScore"}}},
    ]
    hits = list(products.aggregate(pipeline))

    assert hits, f"no hits for {word!r}"
    assert hits[0]["_id"] == pid
