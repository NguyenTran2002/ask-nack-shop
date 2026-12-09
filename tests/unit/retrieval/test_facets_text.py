"""Facet counts with a `text`, on local Atlas (`make up`, then `make test-atlas`): the keyword
search and the filters run as one pipeline, so the counts cover every match.

One database holds 10,500 "widget" products (more than the 10,000 matches an earlier version
stopped at) and a few others with known titles, prices and categories; it is dropped at the end.
FakeEmbedder's vectors mean nothing here: only the keyword index and the filters are exercised.
"""

import time
import uuid
from collections.abc import Iterator

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from nackshop.config import Settings
from nackshop.contracts.products import Price, ProductRecord
from nackshop.contracts.retrieval import FacetRequest, SearchFilters
from nackshop.retrieval.index import build_index
from nackshop.retrieval.search import AtlasRetriever
from nackshop.testing import FakeEmbedder
from nackshop.testing.documents import simple_document

pytestmark = pytest.mark.atlas

CATALOG = "project-2020"
WIDGETS = 10_500
INDEX_TIMEOUT_S = 180.0


def _record(product_id: str, title: str, category: list[str], price: float | None = None):
    return ProductRecord(
        id=product_id,
        catalog=CATALOG,
        title=title,
        category_path=category,
        price=None
        if price is None
        else Price(low=price, high=price, raw=f"${price:.2f}", listed_year=2020),
    )


def _records() -> list[ProductRecord]:
    widgets = [
        _record(f"W{i:09d}", f"Widget number {i}", ["Hardware", "Widgets"], price=5.0)
        for i in range(WIDGETS)
    ]
    others = [
        _record("S000000001", "Red Sprocket Set", ["Hardware", "Sprockets"], price=12.0),
        _record("S000000002", "Blue Sprocket", ["Hardware", "Sprockets"], price=30.0),
        _record("S000000003", "Gear Wheel and Sprocket Kit", ["Hardware", "Gears"], price=45.0),
        _record("S000000004", "Plain Gear", ["Hardware", "Gears"]),
    ]
    return widgets + others


@pytest.fixture(scope="module")
def retriever() -> Iterator[AtlasRetriever]:
    client = MongoClient(Settings().local_mongo_uri, serverSelectionTimeoutMS=5000)
    db: Database = client[f"nackshop_facets_text_{uuid.uuid4().hex[:10]}"]
    try:
        build_index(
            _records(),
            [],
            lambda product_id: None,
            FakeEmbedder(dim=16),
            db,
            catalog=CATALOG,
            render=simple_document,
        )
        deadline = time.monotonic() + INDEX_TIMEOUT_S
        while not all(
            index.get("queryable")
            for name in ("products", "vectors")
            for index in db[name].list_search_indexes()
        ):
            assert time.monotonic() < deadline, "the search indexes never became queryable"
            time.sleep(0.5)
        yield AtlasRetriever({CATALOG: db}, FakeEmbedder(dim=16))
    finally:
        client.drop_database(db.name)
        client.close()


def _counts(retriever: AtlasRetriever, field: str, text: str | None, **filters) -> dict[str, int]:
    filters.setdefault("category_prefix", ["Hardware"])  # so `category` counts the level below it
    request = FacetRequest(field=field, text=text, filters=SearchFilters(**filters))
    return {count.value: count.count for count in retriever.facets(request)}


def test_a_text_that_matches_more_than_ten_thousand_products_counts_all_of_them(retriever):
    counts = _counts(retriever, "category", "widget")

    assert counts == {"Widgets": WIDGETS}


def test_the_text_matches_any_word_in_any_case_and_counts_each_product_once(retriever):
    counts = _counts(retriever, "category", "SPROCKET gear")

    assert counts == {"Sprockets": 2, "Gears": 2}  # "Gear Wheel and Sprocket Kit" counts once


def test_the_filters_apply_to_the_text_matches(retriever):
    cheap = _counts(retriever, "category", "sprocket", price_max=20)
    priced = _counts(retriever, "category", "sprocket gear", price_min=10)

    assert cheap == {"Sprockets": 1}  # only the $12 set; the $5 widgets do not match the text
    assert priced == {"Sprockets": 2, "Gears": 1}  # "Plain Gear" has no price and fails


def test_a_text_that_matches_nothing_counts_nothing(retriever):
    assert _counts(retriever, "category", "submarine") == {}


def test_without_a_text_every_product_is_counted(retriever):
    assert _counts(retriever, "category", None) == {
        "Widgets": WIDGETS,
        "Sprockets": 2,
        "Gears": 2,
    }


def test_the_text_matches_the_category_path_not_only_the_title(retriever):
    # "gears" is in no title (the titles say "Gear"), only in the category path "Gears"
    assert _counts(retriever, "category", "gears") == {"Gears": 2}
