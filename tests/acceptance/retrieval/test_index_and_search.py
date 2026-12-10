"""Acceptance: the Retrieval seat's index build and retriever (`build_index`, `AtlasRetriever`),
on local Atlas (`make up`, then `make test-atlas`).

Both fixture catalogs are built once per run, each into its own fresh database (one database per
catalog, as in production), with `FakeEmbedder` and `render=simple_document`, so nothing waits on
the Catalogs seat; the databases are dropped at the end. Two extended products are built without
a photo. How vectors are stored (int8 or float, 512 or 1,024 dimensions) is the seat's choice:
everything is checked through `AtlasRetriever`. FakeEmbedder's vectors mean nothing, but they are
exact: a query with a product's own document text, or its own photo, gets that product's vector.
(Its title alone does not: a title query's vector is unrelated to the document's, so only the
document text the build indexed is a query whose best match is certain.)

Searches are checked only for: every hit passes the filters, the order fits the sort, at most `k`
hits, and the product whose own document text (or photo) is the query comes back first. Whether
a search drops weak matches, and how text relevance combines with a price or rating sort, is the
seat's design: no test counts hits. Facets are checked against counts computed from the fixture
records under the same filters, never against a search.

The rules checked (`nackshop.testing.retriever.FixtureRetriever` follows the same ones):
- Price filters overlap a product's range: `price_max` keeps `price.low <= max`, `price_min`
  keeps `price.high >= min`; a product with no price fails any price filter. `colors` match the
  primary or the secondary color. `category_prefix`: the path starts with the list. `age_months`
  lies in the age range (an open bound is open); a product whose listing states no age passes
  ("not stated" is not "doesn't match"). `min_rating`: no rating fails.
- Price sorts go by `price.low`, ties by product ID, unpriced products last (both directions).
- A facet value's count is the number of products that filtering on it would return under the
  same filters: a product counts under both its colors. Category (the level below
  `category_prefix`), brand and price band count each product once; a missing value is "unknown".

Skips with `NEEDS ATLAS-LOCAL` when the container is down, and with `STUB:` while a target is a
stub. A build that raises, or whose indexes never become queryable, fails every test that needs
it, with the reason.
"""

import time
import traceback
import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from nackshop.config import Settings
from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.products import Catalog, ProductRecord
from nackshop.contracts.retrieval import (
    FacetRequest,
    Hit,
    IndexStats,
    SearchFilters,
    SearchRequest,
    Sort,
)
from nackshop.retrieval.index import build_index
from nackshop.retrieval.search import AtlasRetriever
from nackshop.testing import FakeEmbedder, fixture_colors, fixture_image, fixture_records
from nackshop.testing.acceptance import skip_if_stub
from nackshop.testing.documents import simple_document

pytestmark = pytest.mark.atlas

CATALOGS: tuple[Catalog, ...] = ("project-2020", "extended-2023")
BOTH = SearchFilters(catalogs=list(CATALOGS))
NO_PHOTO = frozenset({"B0BQJGV4ZM", "B07ZPSG8P5"})  # extended products built without a photo
UNKNOWN = "unknown"
K_ALL = 50  # the largest k a search takes
INDEX_TIMEOUT_S = 120.0

RECORDS: dict[str, ProductRecord] = {
    record.id: record for catalog in CATALOGS for record in fixture_records(catalog)
}
COLORS: dict[str, ColorRecord] = {color.product_id: color for color in fixture_colors()}


@dataclass
class Built:
    dbs: dict[Catalog, Database]
    embedder: FakeEmbedder
    stats: dict[Catalog, IndexStats]
    error: str | None  # what went wrong, with the traceback

    def require(self) -> "Built":
        if self.error is not None:
            pytest.fail(self.error, pytrace=False)
        return self


def _image_for(catalog: Catalog):
    def image_for(product_id: str) -> bytes | None:
        return None if product_id in NO_PHOTO else fixture_image(catalog, product_id)

    return image_for


def _wait_until_queryable(db: Database) -> None:
    """Wait until every search index in `db` is queryable (whatever the seat named them)."""
    deadline = time.monotonic() + INDEX_TIMEOUT_S
    for name in db.list_collection_names(filter={"type": "collection"}):
        while True:
            indexes = list(db[name].list_search_indexes())
            failed = [index for index in indexes if index.get("status") == "FAILED"]
            if failed:
                raise AssertionError(f"search index failed in {name}: {failed}")
            if all(index.get("queryable") for index in indexes):
                break
            if time.monotonic() > deadline:
                raise TimeoutError(f"search indexes in {name} not queryable: {indexes}")
            time.sleep(0.5)


@pytest.fixture(scope="module")
def built() -> Iterator[Built]:
    skip_if_stub(build_index)
    client = MongoClient(Settings().local_mongo_uri, serverSelectionTimeoutMS=5000)
    run = uuid.uuid4().hex[:12]
    dbs: dict[Catalog, Database] = {
        catalog: client[f"nackshop_accept_{run}_{catalog.split('-')[0]}"] for catalog in CATALOGS
    }
    embedder = FakeEmbedder()
    stats: dict[Catalog, IndexStats] = {}
    error = None
    try:
        step = "build_index raised"
        try:
            for catalog in CATALOGS:
                records = fixture_records(catalog)
                ids = {record.id for record in records}
                stats[catalog] = build_index(
                    records,
                    [color for color in fixture_colors() if color.product_id in ids],
                    _image_for(catalog),
                    embedder,
                    dbs[catalog],
                    catalog=catalog,
                    render=simple_document,
                )
            step = "the search indexes build_index created never became queryable"
            for db in dbs.values():
                _wait_until_queryable(db)
        except Exception:
            error = f"{step}:\n{traceback.format_exc()}"
        yield Built(dbs=dbs, embedder=embedder, stats=stats, error=error)
    finally:
        for db in dbs.values():
            client.drop_database(db.name)
        client.close()


def _retriever(built: Built) -> AtlasRetriever:
    built = built.require()
    return AtlasRetriever(built.dbs, built.embedder)


def _doc(pid: str) -> str:
    """The product's document, exactly as the build rendered it."""
    return simple_document(RECORDS[pid], COLORS[pid])


def _photo(pid: str) -> bytes:
    return fixture_image(RECORDS[pid].catalog, pid)


def _search(
    retriever: AtlasRetriever,
    *,
    text: str | None = None,
    image: bytes | None = None,
    filters: SearchFilters | None = None,
    sort: Sort = "relevance",
    k: int = K_ALL,
) -> list[Hit]:
    request = SearchRequest(
        text=text, image=image, filters=filters or SearchFilters(), sort=sort, k=k
    )
    hits = retriever.search(request)
    assert len(hits) <= k
    for hit in hits:
        assert isinstance(hit, Hit)
        record, color = RECORDS[hit.product_id], COLORS[hit.product_id]
        assert (hit.catalog, hit.title, hit.price) == (record.catalog, record.title, record.price)
        assert hit.category_path == record.category_path, hit.product_id
        assert hit.main_image_url == record.main_image_url, hit.product_id
        assert (hit.rating, hit.rating_count) == (record.rating, record.rating_count)
        assert (hit.color_primary, hit.color_secondary) == (
            color.color_primary,
            color.color_secondary,
        )
    return hits


def _ids(hits: list[Hit]) -> list[str]:
    return [hit.product_id for hit in hits]


def _passes(pid: str, filters: SearchFilters) -> bool:
    """Whether a fixture product passes `filters`, by the rules in the module docstring."""
    record, color = RECORDS[pid], COLORS.get(pid)
    if record.catalog not in filters.catalogs:
        return False
    prefix = filters.category_prefix
    if prefix and record.category_path[: len(prefix)] != prefix:
        return False
    if filters.price_min is not None or filters.price_max is not None:
        if record.price is None:
            return False
        if filters.price_max is not None and record.price.low > filters.price_max:
            return False
        if filters.price_min is not None and record.price.high < filters.price_min:
            return False
    if filters.colors:
        named = {color.color_primary, color.color_secondary} - {None} if color else set()
        if not named & set(filters.colors):
            return False
    if filters.age_months is not None and record.age is not None:  # no age stated: kept
        age = record.age
        if age.min_months is not None and filters.age_months < age.min_months:
            return False
        if age.max_months is not None and filters.age_months > age.max_months:
            return False
    if filters.min_rating is not None:
        if record.rating is None or record.rating < filters.min_rating:
            return False
    return True


def _matching(filters: SearchFilters) -> list[str]:
    return [pid for pid in RECORDS if _passes(pid, filters)]


# --- the build --------------------------------------------------------------------------------


def test_index_stats_count_every_product(built):
    skip_if_stub(build_index)
    built = built.require()
    assert {RECORDS[pid].catalog for pid in NO_PHOTO} == {"extended-2023"}

    for catalog in CATALOGS:
        stats = built.stats[catalog]
        assert isinstance(stats, IndexStats)
        assert stats.catalog == catalog
        assert stats.products == len(fixture_records(catalog))
        assert stats.missing_images == (len(NO_PHOTO) if catalog == "extended-2023" else 0)
        assert stats.vectors >= stats.products - stats.missing_images  # every photo is embedded


# --- search -----------------------------------------------------------------------------------


@pytest.mark.parametrize("k", [1, 3, 8])
def test_a_text_search_returns_hits_by_score_at_most_k(built, k):
    skip_if_stub(build_index, AtlasRetriever)
    retriever = _retriever(built)
    pid = "B01MYTOKV8"  # one of five near-identical helmet titles

    hits = _search(retriever, text=_doc(pid), k=k)

    assert 1 <= len(hits) <= k
    assert hits[0].product_id == pid
    scores = [hit.score for hit in hits]
    assert scores == sorted(scores, reverse=True)


@pytest.mark.parametrize(
    "pid",
    [
        "B01MYTOKV8",  # one of five near-identical helmet titles
        "B07PF1R8LS",  # no category
        "1604189274",  # an all-digit ID
        "B09G7K3JWQ",  # extended
        "B0BQJGV4ZM",  # extended, built without a photo
    ],
)
def test_a_products_own_document_text_finds_it_first(built, pid):
    skip_if_stub(build_index, AtlasRetriever)
    retriever = _retriever(built)

    for filters in (SearchFilters(catalogs=[RECORDS[pid].catalog]), BOTH):
        hits = _search(retriever, text=_doc(pid), filters=filters, k=8)
        assert hits and hits[0].product_id == pid


@pytest.mark.parametrize("pid", ["B01MYTOKV8", "B00M553N6G", "B0759QPP3J", "B09G7K3JWQ"])
def test_a_products_own_photo_finds_it_first(built, pid):
    skip_if_stub(build_index, AtlasRetriever)
    retriever = _retriever(built)

    for filters in (SearchFilters(catalogs=[RECORDS[pid].catalog]), BOTH):
        hits = _search(retriever, image=_photo(pid), filters=filters, k=5)
        assert hits and hits[0].product_id == pid
        scores = [hit.score for hit in hits]
        assert scores == sorted(scores, reverse=True)


def test_the_default_filters_search_the_project_catalog_only(built):
    skip_if_stub(build_index, AtlasRetriever)
    retriever = _retriever(built)
    extended = "B09G7K3JWQ"

    for hits in (
        _search(retriever, text=_doc(extended)),
        _search(retriever, image=_photo(extended)),
    ):
        assert {hit.catalog for hit in hits} <= {"project-2020"}
        assert extended not in _ids(hits)
    project = "B01MYTOKV8"
    assert _search(retriever, text=_doc(project))[0].product_id == project
    assert _search(retriever, image=_photo(project))[0].product_id == project
    only_extended = _search(
        retriever, image=_photo(extended), filters=SearchFilters(catalogs=["extended-2023"])
    )
    assert {hit.catalog for hit in only_extended} == {"extended-2023"}
    assert only_extended[0].product_id == extended


@dataclass(frozen=True)
class FilterCase:
    filters: SearchFilters
    kept: tuple[str, ...]  # products that pass the filters
    dropped: tuple[str, ...]  # products that fail them


FILTER_CASES: dict[str, FilterCase] = {
    "price_max keeps an overlapping range": FilterCase(
        SearchFilters(price_max=20),
        kept=("B07PF1R8LS", "B01M7XK12R"),  # $18.66; $5.99 - $24.71
        dropped=("B01MYTOKV8", "B07SPV6B1F"),  # $33.81; no price
    ),
    "price_min keeps an overlapping range": FilterCase(
        SearchFilters(price_min=30),
        kept=("B07944PNH6", "B01MYTOKV8"),  # $29.44 - $49.99; $33.81
        dropped=("B07PF1R8LS", "B076QM9P5W"),  # $18.66; no price
    ),
    "a price window inside a range": FilterCase(
        SearchFilters(price_min=240, price_max=300),
        kept=("B0759QPP3J",),  # $236.89 - $349.99
        dropped=("B07KMVJJK7",),  # $237.68
    ),
    "a price filter drops unpriced products": FilterCase(
        SearchFilters(price_max=1000),
        kept=("B076S8MJBY",),
        dropped=("B07SPV6B1F", "B0164GYRBG"),
    ),
    "colors match the secondary color": FilterCase(
        SearchFilters(colors=["red"]),
        kept=("B007CMDSFI", "B000KELVG8"),  # black and red; red
        dropped=("B00M553N6G",),  # black
    ),
    "colors match any listed color": FilterCase(
        SearchFilters(colors=["green", "yellow"]),
        kept=("B0024KUMKC", "B00TV3NLVW"),  # yellow; gray and green
        dropped=("B07KMVJJK7",),  # blue and white
    ),
    "category_prefix": FilterCase(
        SearchFilters(category_prefix=["Toys & Games", "Puzzles"]),
        kept=("B075DQVM4X",),
        dropped=("B07PF1R8LS", "B07GXMCWT5"),  # no category; another Toys & Games branch
    ),
    "age_months within the range": FilterCase(
        SearchFilters(age_months=24),
        kept=("B07GXMCWT5", "B07Y45KHTS"),  # 3-24 months; 24 months and up
        dropped=("B07DD1KVVY", "B07PF1R8LS"),  # 3-10 months; 36 months to 10 years
    ),
    "age_months keeps a product whose listing states no age": FilterCase(
        SearchFilters(catalogs=list(CATALOGS), age_months=24),
        kept=("B01MYTOKV8", "B07ZPSG8P5"),  # no age (2020); no age (extended, no photo)
        dropped=("B07DD1KVVY",),  # 3-10 months
    ),
    "age_months with another filter keeps no-age products only if they pass it": FilterCase(
        SearchFilters(catalogs=list(CATALOGS), age_months=24, price_max=20),
        kept=("B07ZPSG8P5", "B07GXMCWT5"),  # no age, $11.98; 3-24 months, $7.99
        dropped=("B01MYTOKV8", "B076QM9P5W"),  # no age but $33.81; no age, no price
    ),
    "min_rating drops the unrated": FilterCase(
        SearchFilters(catalogs=["extended-2023"], min_rating=4.4),
        kept=("B09G7K3JWQ", "B0BZGXZBJK"),  # 4.8; 4.4
        dropped=("B09HXCRK75", "B0BGXFZDBH"),  # 4.0; unrated
    ),
    "min_rating 0 still drops the unrated": FilterCase(
        SearchFilters(catalogs=["extended-2023"], min_rating=0),
        kept=("B09X9XW42H",),  # 1.3
        dropped=("B0BGXFZDBH",),
    ),
    "filters combine across catalogs": FilterCase(
        SearchFilters(catalogs=list(CATALOGS), price_max=20, colors=["pink"]),
        kept=("B07ZPSG8P5", "B074CFGLHK", "B000ROC3VI"),  # extended, no photo; secondary; 2020
        dropped=("B07944PNH6", "B01GINVN1W"),  # pink but $29.44 and up; pink, no price
    ),
}


@pytest.mark.parametrize("case", FILTER_CASES.values(), ids=FILTER_CASES.keys())
def test_filters_hold_for_every_hit(built, case):
    skip_if_stub(build_index, AtlasRetriever)
    assert all(_passes(pid, case.filters) for pid in case.kept)  # the case itself is right
    assert not any(_passes(pid, case.filters) for pid in case.dropped)
    retriever = _retriever(built)

    for pid in case.kept + case.dropped:
        by_text = _search(retriever, text=_doc(pid), filters=case.filters)
        by_photo = []
        if pid not in NO_PHOTO:
            by_photo = _search(retriever, image=_photo(pid), filters=case.filters)
        for hits in (by_text, by_photo):
            failing = [hit.product_id for hit in hits if not _passes(hit.product_id, case.filters)]
            assert not failing, f"hits that fail the filters: {failing}"
        if pid in case.kept:  # it passes the filters and is the query: first
            assert by_text and by_text[0].product_id == pid, pid
            assert pid in NO_PHOTO or (by_photo and by_photo[0].product_id == pid), pid
        else:
            assert pid not in _ids(by_text) + _ids(by_photo), pid


# --- sorts ------------------------------------------------------------------------------------


def _price_key(hit: Hit, sort: Sort) -> tuple:
    if hit.price is None:
        return (True, 0.0, hit.product_id)
    return (False, hit.price.low if sort == "price_asc" else -hit.price.low, hit.product_id)


# Queries for the sort tests: products' own document texts (each certain to match at least its
# product: priced, a range, unpriced, rated, unrated) and two plain phrases.
SORT_QUERIES: tuple[str, ...] = (
    *(_doc(pid) for pid in ("B01MYTOKV8", "B0759QPP3J", "B07SPV6B1F", "B07LB5K5LC")),
    *(_doc(pid) for pid in ("B09G7K3JWQ", "B0BGXFZDBH", "B081HGCSTV")),
    "Toys & Games",
    "helmet",
)


@pytest.mark.parametrize("sort", ["price_asc", "price_desc"])
def test_price_sorts_by_low_price_then_id_unpriced_last(built, sort):
    skip_if_stub(build_index, AtlasRetriever)
    retriever = _retriever(built)

    for filters in (SearchFilters(), BOTH):
        for text in SORT_QUERIES:
            hits = _search(retriever, text=text, filters=filters, sort=sort)
            assert all(_passes(hit.product_id, filters) for hit in hits)
            keys = [_price_key(hit, sort) for hit in hits]
            assert keys == sorted(keys), text[:40]
        own = _search(retriever, text=_doc("B01MYTOKV8"), filters=filters, sort=sort)
        assert own, "a product's own document text matches at least that product"


def test_rating_sort_puts_the_best_rated_first_unrated_last(built):
    skip_if_stub(build_index, AtlasRetriever)
    retriever = _retriever(built)
    filters = SearchFilters(catalogs=["extended-2023"])

    for text in SORT_QUERIES:
        hits = _search(retriever, text=text, filters=filters, sort="rating")
        assert all(_passes(hit.product_id, filters) for hit in hits)
        keys = [(hit.rating is None, -(hit.rating or 0.0)) for hit in hits]
        assert keys == sorted(keys), text[:40]
    assert _search(retriever, text=_doc("B09G7K3JWQ"), filters=filters, sort="rating")


# --- get_products -----------------------------------------------------------------------------


def test_get_products_round_trips_in_the_order_asked(built):
    skip_if_stub(build_index, AtlasRetriever)
    retriever = _retriever(built)
    ids = ["B09G7K3JWQ", "B01MYTOKV8", "1604189274", "B0BGXFZDBH", "B07SPV6B1F", "B0BQJGV4ZM"]

    records = retriever.get_products(ids)

    assert [record.id for record in records] == ids
    for record in records:
        assert isinstance(record, ProductRecord)
        assert record == RECORDS[record.id]
    unknown = retriever.get_products(["B07SPV6B1F", "B000000000", "B09G7K3JWQ"])
    assert [record.id for record in unknown] == ["B07SPV6B1F", "B09G7K3JWQ"]


# --- facets -----------------------------------------------------------------------------------

FACET_FILTERS: dict[str, SearchFilters] = {
    "default": SearchFilters(),
    "price_max": SearchFilters(price_max=20),
    "both catalogs": BOTH,
    "category_prefix": SearchFilters(category_prefix=["Toys & Games"]),
    "rated extended": SearchFilters(catalogs=["extended-2023"], min_rating=4.0),
    # The $match path: an age filter counts the products whose listing states no age too.
    "age, no-age products kept": SearchFilters(catalogs=list(CATALOGS), age_months=24),
}


def _counts(facets) -> dict[str, int]:
    values = [facet.value for facet in facets]
    assert len(values) == len(set(values)), f"a value listed twice: {values}"
    return {facet.value: facet.count for facet in facets if facet.count}


@pytest.mark.parametrize("filters", FACET_FILTERS.values(), ids=FACET_FILTERS.keys())
def test_color_facet_counts_both_colors_of_each_product(built, filters):
    skip_if_stub(build_index, AtlasRetriever)
    retriever = _retriever(built)
    expected: Counter[str] = Counter()
    for pid in _matching(filters):
        color = COLORS[pid]
        expected.update({color.color_primary, color.color_secondary} - {None})

    counts = _counts(retriever.facets(FacetRequest(field="color", filters=filters)))

    assert counts == dict(expected)
    for value, count in counts.items():  # what filtering on that color would keep
        narrowed = SearchFilters.model_validate(filters.model_dump() | {"colors": [value]})
        assert count == len(_matching(narrowed)), value


def _single_value(pid: str, field: str, prefix: list[str]) -> str:
    record = RECORDS[pid]
    if field == "category":
        path = record.category_path
        return path[len(prefix)] if len(path) > len(prefix) else UNKNOWN
    return record.brand or UNKNOWN


@pytest.mark.parametrize("field", ["category", "brand", "price_band"])
@pytest.mark.parametrize("filters", FACET_FILTERS.values(), ids=FACET_FILTERS.keys())
def test_single_valued_facets_count_each_product_once(built, field, filters):
    skip_if_stub(build_index, AtlasRetriever)
    retriever = _retriever(built)
    matching = _matching(filters)

    counts = _counts(retriever.facets(FacetRequest(field=field, filters=filters)))

    assert sum(counts.values()) == len(matching)
    if field == "price_band":
        unpriced = sum(RECORDS[pid].price is None for pid in matching)
        assert counts.get(UNKNOWN, 0) == unpriced
    else:
        prefix = filters.category_prefix or []
        assert counts == dict(Counter(_single_value(pid, field, prefix) for pid in matching))
