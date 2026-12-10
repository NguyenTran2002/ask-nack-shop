"""Unit tests for the retrieval layer's offline pieces: 8-bit vectors, the stored filter fields,
the F23 filters as MongoDB filters, sorts, price bands and `build_index`'s input checks. The
acceptance tests (`make test-atlas`) check the whole thing on local Atlas."""

from datetime import UTC, datetime

import numpy as np
import pytest
from bson.binary import BinaryVectorDtype

from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.products import Age, Price, ProductRecord
from nackshop.contracts.retrieval import Hit, SearchFilters
from nackshop.retrieval.index import build_index
from nackshop.retrieval.schema import (
    AGE_OPEN_MAX,
    category_key,
    category_prefixes,
    filter_fields,
    mongo_filter,
    price_band,
    product_document,
    quantize,
    vector_document,
)
from nackshop.retrieval.search import _facet_value, _sort_key
from nackshop.testing import FakeEmbedder
from nackshop.testing.documents import simple_document

PRICE = Price(low=5.99, high=24.71, raw="$5.99 - $24.71", listed_year=2020)
RECORD = ProductRecord(
    id="B0TESTFULL",
    catalog="project-2020",
    title="Wooden Stacking Rings",
    category_path=["Toys & Games", "Baby & Toddler Toys", "Stacking Toys"],
    price=PRICE,
    age=Age(min_months=18, max_months=None, raw="18monthsandup"),
    brand="Maple Works",
)
SPARSE = ProductRecord(id="B0TESTSPRS", catalog="project-2020", title="Mystery Box")


def _color(product_id: str, primary, secondary=None) -> ColorRecord:
    return ColorRecord(
        product_id=product_id,
        color_primary=primary,
        color_secondary=secondary,
        model="test",
        prompt_version="test",
        created_at=datetime(2026, 12, 8, tzinfo=UTC),
    )


# --- 8-bit vectors ----------------------------------------------------------------------------


def test_quantize_packs_int8_and_keeps_the_direction():
    vector = FakeEmbedder(dim=64).embed_query("a doll")

    packed = quantize(vector)

    assert packed.as_vector().dtype == BinaryVectorDtype.INT8
    values = np.array(packed.as_vector().data, dtype=float)
    assert len(values) == 64
    assert np.max(np.abs(values)) == 127
    cosine = values @ np.array(vector) / (np.linalg.norm(values) * np.linalg.norm(vector))
    assert cosine > 0.999


def test_quantize_ignores_scale_and_survives_a_zero_vector():
    vector = FakeEmbedder(dim=16).embed_query("a doll")

    assert quantize(vector).as_vector().data == quantize([3 * x for x in vector]).as_vector().data
    assert quantize([0.0, 0.0, 0.0]).as_vector().data == [0, 0, 0]


# --- stored fields ----------------------------------------------------------------------------


def test_category_prefixes_list_every_level():
    assert category_prefixes([]) == []
    assert category_prefixes(["A", "B"]) == [category_key(["A"]), category_key(["A", "B"])]


def test_category_keys_are_stable_distinct_and_fit_a_signed_64_bit_integer():
    paths = [["Toys"], ["Toys", "Puzzles"], ["Toys", "Games"], ["Toy", "sPuzzles"], ["A", "B"]]
    keys = [category_key(path) for path in paths]

    assert keys == [category_key(path) for path in paths]  # the same every time
    assert len(set(keys)) == len(paths) and all(0 <= key < 2**63 for key in keys)


def test_filter_fields_of_a_full_and_a_sparse_product():
    full = filter_fields(RECORD, _color("B0TESTFULL", "red", "blue"))

    assert full["price_low"] == 5.99 and full["price_high"] == 24.71
    assert (full["age_min"], full["age_max"]) == (18, AGE_OPEN_MAX)  # "18 months and up"
    assert full["colors"] == ["red", "blue"]
    assert full["category_prefixes"][-1] == category_key(RECORD.category_path)
    assert "rating" not in full  # 2020 products have none

    sparse = filter_fields(SPARSE, None)
    assert sparse == {"colors": [], "category_prefixes": []}  # no price, age or rating fields


def test_a_color_row_with_no_primary_gives_no_colors():
    assert filter_fields(RECORD, _color("B0TESTFULL", None))["colors"] == []


def test_product_document_nests_the_record_and_flattens_the_color():
    color = _color("B0TESTFULL", "red")
    doc = product_document(RECORD, color)

    assert doc["_id"] == "B0TESTFULL"
    assert ProductRecord.model_validate(doc["record"]) == RECORD  # no _id to drop
    assert (doc["color_primary"], doc["color_secondary"]) == ("red", None)
    assert doc["brand"] == "Maple Works"
    assert "document" not in doc and "title" not in doc  # the text lives once, in `record`
    assert "brand" not in product_document(SPARSE, None)


def test_vector_document_carries_the_packed_vector_and_the_filter_fields_only():
    doc = vector_document(RECORD, _color("B0TESTFULL", "red"), "image", [0.5, -1.0, 0.25])

    assert doc["_id"] == "B0TESTFULL:image" and doc["product_id"] == "B0TESTFULL"
    assert doc["embedding"].as_vector().data == [64, -127, 32]
    assert "kind" not in doc and doc["colors"] == ["red"]
    assert doc["category_prefixes"] == category_prefixes(RECORD.category_path)


# --- filters ----------------------------------------------------------------------------------


def test_no_filters_is_an_empty_mongo_filter():
    assert mongo_filter(SearchFilters()) == {}
    assert mongo_filter(SearchFilters(catalogs=["extended-2023"])) == {}  # picks a database


def test_price_filters_overlap_the_range():
    assert mongo_filter(SearchFilters(price_max=20)) == {"price_low": {"$lte": 20}}
    assert mongo_filter(SearchFilters(price_min=30)) == {"price_high": {"$gte": 30}}


def test_age_color_rating_and_category_filters():
    filters = SearchFilters(
        age_months=24,
        colors=["red", "blue"],
        min_rating=0,
        category_prefix=["Toys & Games", "Puzzles"],
    )

    clauses = mongo_filter(filters)["$and"]

    # The range holds the age, or the listing states none (F23 amended, F73: "not stated" is not
    # "doesn't match"); $or, $and and $exists are all vector-search filter operators.
    within = {"$and": [{"age_min": {"$lte": 24}}, {"age_max": {"$gte": 24}}]}
    assert {"$or": [within, {"age_min": {"$exists": False}}]} in clauses
    assert {"colors": {"$in": ["red", "blue"]}} in clauses
    assert {"rating": {"$gte": 0}} in clauses  # a missing rating still fails
    assert {"category_prefixes": category_key(["Toys & Games", "Puzzles"])} in clauses


# --- sorts and facets -------------------------------------------------------------------------


def _hit(product_id: str, score: float, price: float | None = None, rating: float | None = None):
    return Hit(
        product_id=product_id,
        catalog="project-2020",
        score=score,
        title=product_id,
        price=None
        if price is None
        else Price(low=price, high=price, raw=f"${price}", listed_year=2020),
        rating=rating,
    )


def test_sorts_break_ties_by_id_and_put_missing_values_last():
    hits = [
        _hit("B000000003", 0.9, price=5.0, rating=4.0),
        _hit("B000000001", 0.5, price=5.0),
        _hit("B000000002", 0.7),
        _hit("B000000004", 0.1, price=2.0, rating=4.5),
    ]

    def ids(sort):
        return [h.product_id for h in sorted(hits, key=lambda h: _sort_key(h, sort))]

    assert ids("relevance") == ["B000000003", "B000000002", "B000000001", "B000000004"]
    assert ids("price_asc") == ["B000000004", "B000000001", "B000000003", "B000000002"]
    assert ids("price_desc") == ["B000000001", "B000000003", "B000000004", "B000000002"]
    assert ids("rating") == ["B000000004", "B000000003", "B000000001", "B000000002"]


@pytest.mark.parametrize(
    ("price", "band"),
    [
        (0.5, "under $10"),
        (9.99, "under $10"),
        (10, "$10-$25"),
        (249.99, "$100-$250"),
        (250, "$250 and up"),
    ],
)
def test_price_bands_run_to_the_next_lower_bound(price, band):
    assert price_band(price) == band


def test_facet_values_name_price_bands_from_their_lower_bound():
    assert _facet_value("price_band", 25.0) == "$25-$50"
    assert _facet_value("price_band", "unknown") == "unknown"
    assert _facet_value("brand", "Maple Works") == "Maple Works"


# --- build_index input checks (no database is touched) ----------------------------------------


def _build(records, catalog="project-2020"):
    return build_index(
        records, [], lambda pid: None, FakeEmbedder(dim=8), None, catalog=catalog,
        render=simple_document,
    )  # fmt: skip


def test_build_index_rejects_a_repeated_product_id():
    with pytest.raises(ValueError, match="repeated product IDs"):
        _build([RECORD, RECORD])


def test_build_index_rejects_a_record_from_another_catalog():
    with pytest.raises(ValueError, match="another catalog"):
        _build([RECORD], catalog="extended-2023")
