"""The retriever wiring (F44) on local Atlas (`make up`, then `make test-atlas`): the startup probe
reads a real build, and `build_services` serves the real `AtlasRetriever` over it, behind the
guard, with query embeddings through the metered client. The project fixture catalog is built once
with `FakeEmbedder` into a fresh database; Voyage is a fake that embeds like `FakeEmbedder`, so a
product's own document text finds it first. The databases are dropped at the end."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from pymongo import MongoClient

from nackshop.agent import services as services_module
from nackshop.agent.atlas import (
    EXTENDED_UNAVAILABLE,
    CatalogGuard,
    RetrievalUnavailable,
    RetrieverStartupError,
    probe_catalog,
)
from nackshop.agent.services import build_services
from nackshop.config import Settings
from nackshop.contracts.retrieval import SearchFilters, SearchRequest
from nackshop.retrieval.index import build_index
from nackshop.retrieval.schema import KEYWORD_INDEX, PRODUCTS
from nackshop.retrieval.search import AtlasRetriever
from nackshop.testing import FakeEmbedder, fixture_colors, fixture_image, fixture_records
from nackshop.testing.acceptance import skip_if_stub
from nackshop.testing.documents import simple_document
from nackshop.testing.services import make_settings

pytestmark = pytest.mark.atlas

DIM = 128


@dataclass
class Local:
    client: MongoClient
    uri: str
    project: str  # the built project catalog's database
    extended: str  # an extended-range database nothing was built into
    live: str  # the ledger's database
    embedder: FakeEmbedder


@pytest.fixture(scope="module")
def local() -> Iterator[Local]:
    skip_if_stub(build_index)
    uri = Settings().local_mongo_uri
    client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    run = uuid.uuid4().hex[:12]
    names = [f"nackshop_wire_{run}_{part}" for part in ("project", "extended", "live")]
    embedder = FakeEmbedder(dim=DIM)
    records = fixture_records("project-2020")
    try:
        build_index(
            records,
            fixture_colors(),
            lambda pid: fixture_image("project-2020", pid),
            embedder,
            client[names[0]],
            catalog="project-2020",
            render=simple_document,
        )
        yield Local(client, uri, *names, embedder=embedder)
    finally:
        for name in names:
            client.drop_database(name)
        client.close()


def test_the_probe_reads_a_real_build(local):
    status = probe_catalog(local.client[local.project], "project-2020")
    assert status.live, status.reason
    assert status.dim == DIM and status.products == len(fixture_records("project-2020"))
    nothing = probe_catalog(local.client[local.extended], "extended-2023")
    assert not nothing.live and "is empty or missing" in nothing.reason


@pytest.fixture
def wired(local, monkeypatch):
    """`build_services` on local Atlas: the catalog and ledger databases renamed to the test's,
    and a Voyage client that embeds text like the build's `FakeEmbedder`."""
    monkeypatch.setattr(services_module, "DB_PROJECT", local.project)
    monkeypatch.setattr(services_module, "DB_EXTENDED", local.extended)
    monkeypatch.setattr(services_module, "DB_LIVE", local.live)

    def embed(*, inputs, model, input_type, output_dimension):
        assert output_dimension == DIM and input_type == "query"
        vectors = [local.embedder.embed_query(text) for [text] in inputs]
        return SimpleNamespace(embeddings=vectors, text_tokens=11, image_pixels=0)

    monkeypatch.setattr(
        services_module,
        "_voyage_connector",
        lambda key: lambda timeout_s: SimpleNamespace(multimodal_embed=embed),
    )
    return make_settings(
        mongo_uri_project=local.uri, mongo_uri_extended=local.uri, voyage_api_key="test-key"
    )


def test_build_services_serves_the_real_retriever_over_the_build(local, wired):
    services = build_services(wired)
    assert services.retriever_kind == "atlas" and services.live_catalogs == ("project-2020",)
    assert isinstance(services.retriever, CatalogGuard)
    assert isinstance(services.retriever.inner, AtlasRetriever)
    record = fixture_records("project-2020")[3]
    color = next((c for c in fixture_colors() if c.product_id == record.id), None)
    hits = services.retriever.search(SearchRequest(text=simple_document(record, color)))
    assert hits[0].product_id == record.id
    [entry] = local.client[local.live]["ledger"].find({}, {"_id": 0})
    assert (entry["provider"], entry["input_tokens"]) == ("voyage", 11)
    assert entry["cost_source"] == "free"
    extended = SearchFilters(catalogs=["extended-2023"])
    with pytest.raises(RetrievalUnavailable) as raised:
        services.retriever.search(SearchRequest(text="echo dot", filters=extended))
    assert str(raised.value) == EXTENDED_UNAVAILABLE


def test_a_project_catalog_without_its_keyword_index_stops_the_process(local, wired):
    # Last in the module: it takes an index away from the shared build.
    products = local.client[local.project][PRODUCTS]
    products.drop_search_index(KEYWORD_INDEX)
    with pytest.raises(RetrieverStartupError, match="keyword"):
        build_services(wired)
