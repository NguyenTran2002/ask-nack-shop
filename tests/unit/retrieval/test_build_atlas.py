"""The build runner on local Atlas (`make up`, then `make test-atlas`): a build, then a staged
rebuild over the same database (written beside the live catalog, then renamed over it, with the
search indexes dropped and recreated), and a rebuild whose swap fails before any data moves, which
must put the old search indexes back from their own definitions. `FakeEmbedder` only; a fresh
database, dropped at the end."""

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from nackshop.catalogs.document import render_document
from nackshop.config import Settings
from nackshop.contracts.ids import image_path
from nackshop.contracts.retrieval import SearchFilters, SearchRequest
from nackshop.retrieval import build
from nackshop.retrieval.build import (
    BUILD_INFO,
    STAGING_SUFFIX,
    TARGETS,
    BuildFailed,
    CachedEmbedder,
    EmbeddingCache,
    run_build,
)
from nackshop.retrieval.schema import KEYWORD_INDEX, PRODUCTS, VECTOR_INDEX, VECTORS
from nackshop.retrieval.search import AtlasRetriever
from nackshop.testing import FakeEmbedder, fixture_colors, fixture_records

pytestmark = pytest.mark.atlas

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
RECORDS = fixture_records("project-2020")
COLORS = [c for c in fixture_colors() if c.product_id in {r.id for r in RECORDS}]
DIM = 64


def image_for(product_id: str) -> bytes | None:
    path = image_path("project-2020", product_id, FIXTURES)
    return path.read_bytes() if path.is_file() else None


@pytest.fixture
def db() -> Iterator[Database]:
    client = MongoClient(Settings().local_mongo_uri, serverSelectionTimeoutMS=5000)
    name = f"nackshop_build_{uuid.uuid4().hex[:12]}"
    try:
        yield client[name]
    finally:
        client.drop_database(name)
        client.close()


def embedder(cache: EmbeddingCache, inner: FakeEmbedder) -> CachedEmbedder:
    return CachedEmbedder(inner, cache, token_cap=10**12, pixel_cap=10**15)


def build_into(db: Database, records, cache: EmbeddingCache, inner: FakeEmbedder):
    return run_build(
        TARGETS["project-2020"],
        records,
        COLORS,
        image_for,
        embedder(cache, inner),
        db,
        index_drop_timeout_s=120,
        search_index_timeout_s=120,
    )


def finds_first(db: Database, record) -> bool:
    color = next((c for c in COLORS if c.product_id == record.id), None)
    hits = AtlasRetriever({"project-2020": db}, FakeEmbedder(DIM)).search(
        SearchRequest(
            text=render_document(record, color),
            filters=SearchFilters(catalogs=["project-2020"]),
            k=5,
        )
    )
    return bool(hits) and hits[0].product_id == record.id


def index_names(db: Database, name: str) -> list[str]:
    return sorted(i["name"] for i in db[name].list_search_indexes())


def test_a_staged_rebuild_swaps_the_catalog_and_reads_the_cache(db, tmp_path):
    cache = EmbeddingCache(tmp_path / "cache.sqlite", model="fake", dim=DIM)
    first = FakeEmbedder(DIM)
    build_into(db, RECORDS[:20], cache, first)
    assert first.texts_embedded == 20
    assert finds_first(db, RECORDS[7])

    again = FakeEmbedder(DIM)
    stats = build_into(db, RECORDS, cache, again)

    assert again.texts_embedded == len(RECORDS) - 20  # the first twenty came from the cache
    assert stats.products == db[PRODUCTS].count_documents({}) == len(RECORDS)
    assert index_names(db, PRODUCTS) == [KEYWORD_INDEX]
    assert index_names(db, VECTORS) == [VECTOR_INDEX]
    assert PRODUCTS + STAGING_SUFFIX not in db.list_collection_names()
    assert db[BUILD_INFO].find_one({"_id": "current"})["products"] == len(RECORDS)
    assert finds_first(db, RECORDS[42])  # a product only the new catalog has


def test_a_swap_that_fails_before_data_moves_puts_the_old_indexes_back(db, tmp_path, monkeypatch):
    cache = EmbeddingCache(tmp_path / "cache.sqlite", model="fake", dim=DIM)
    build_into(db, RECORDS[:20], cache, FakeEmbedder(DIM))

    def broken_rename(db, name):
        raise RuntimeError("rename refused")

    monkeypatch.setattr(build, "_rename_staged", broken_rename)
    with pytest.raises(BuildFailed, match="still holds the old catalog .* restored"):
        build_into(db, RECORDS, cache, FakeEmbedder(DIM))

    assert db[PRODUCTS].count_documents({}) == 20
    assert index_names(db, PRODUCTS) == [KEYWORD_INDEX]
    assert index_names(db, VECTORS) == [VECTOR_INDEX]
    assert finds_first(db, RECORDS[7])  # searchable again, through the recreated indexes
