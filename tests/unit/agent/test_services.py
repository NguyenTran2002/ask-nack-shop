from dataclasses import dataclass
from types import SimpleNamespace

import openai
import pytest
from pymongo import MongoClient

from nackshop.agent import services as services_module
from nackshop.agent.atlas import (
    EXTENDED_UNAVAILABLE,
    CatalogGuard,
    MeteredVoyageClient,
    RetrievalUnavailable,
    RetrieverStartupError,
    ReusedQueryEmbeddings,
)
from nackshop.agent.cards import ColorTable
from nackshop.agent.intake import FirstReader
from nackshop.agent.services import (
    MONGO_OPTIONS,
    SEARCH_FLOORS,
    NoKeyChatClient,
    Services,
    build_services,
)
from nackshop.agent.state import ConversationState
from nackshop.config import DB_EXTENDED, DB_LIVE, DB_PROJECT
from nackshop.contracts.llm import ChatClient
from nackshop.contracts.retrieval import SearchFilters, SearchRequest
from nackshop.contracts.stub import is_stub, stub
from nackshop.ledger.store import InMemoryLedger, MongoLedger
from nackshop.partners import subagent
from nackshop.pricing import tool as pricing_tool
from nackshop.retrieval.embedder import VoyageEmbedder
from nackshop.retrieval.search import AtlasRetriever
from nackshop.testing.fixtures import fixture_colors
from nackshop.testing.services import make_settings
from tests.unit.agent.conftest import FakeDatabase, catalog_db


def test_seat_functions_plug_in_only_when_real():
    services = build_services(make_settings())
    assert (services.price_stats is None) == is_stub(pricing_tool.price_stats)
    assert (services.partner_search is None) == is_stub(subagent.run_partner_search)
    assert services.retriever_kind == "fixture" and isinstance(services.chat, NoKeyChatClient)
    assert isinstance(services.ledger, InMemoryLedger)


def test_the_first_reader_is_built_unless_the_setting_turns_it_off():
    assert isinstance(build_services(make_settings()).first_reader, FirstReader)
    assert build_services(make_settings(intake_guard=False)).first_reader is None
    assert Services(None, None, None, None).first_reader is None  # type: ignore[arg-type]


def test_real_seat_code_is_used_once_its_stub_marker_is_gone(monkeypatch):
    def real_price_stats(*args, **kwargs): ...

    def real_partner_search(*args, **kwargs): ...

    class RealCatalog:
        def __init__(self, profile_url):
            self.profile_url = profile_url

    monkeypatch.setattr(services_module, "price_stats", real_price_stats)
    monkeypatch.setattr(services_module, "run_partner_search", real_partner_search)
    monkeypatch.setattr(services_module, "ShopifyCatalogClient", RealCatalog)

    services = build_services(make_settings(partner_profile_url="https://example.test/profile"))
    assert services.price_stats is real_price_stats
    assert services.partner_search is real_partner_search
    assert services.partner_catalog.profile_url == "https://example.test/profile"
    # No profile URL, no catalog, even when the class is real.
    assert build_services(make_settings()).partner_catalog is None


def test_a_stub_catalog_class_is_never_built(monkeypatch):
    # Its own stub class, so the test holds once the Partners seat makes ShopifyCatalogClient real.
    @stub
    class StubCatalog:
        def __init__(self, profile_url):
            raise AssertionError("a stub catalog class must never be built")

    monkeypatch.setattr(services_module, "ShopifyCatalogClient", StubCatalog)
    services = build_services(make_settings(partner_profile_url="https://example.test/profile"))
    assert services.partner_catalog is None


def test_no_key_chat_client_fails_with_the_missing_variable():
    client = NoKeyChatClient()
    assert isinstance(client, ChatClient)
    try:
        client.chat.completions.create(model="m", messages=[])
    except RuntimeError as error:
        assert str(error) == "OPENROUTER_API_KEY is not set"
    else:
        raise AssertionError("expected a RuntimeError")


def test_a_key_builds_the_openrouter_client():
    settings = make_settings(openrouter_api_key="sk-test", model_timeout_s=12.5)
    chat = build_services(settings).chat
    assert isinstance(chat, openai.OpenAI)
    assert str(chat.base_url).startswith(settings.openrouter_base_url)
    assert chat.timeout == 12.5
    assert chat.max_retries == 0  # OpenRouter's provider fallbacks retry; the SDK never does


def test_the_ledgers_mongo_client_fails_fast(monkeypatch):
    opened: list[tuple] = []

    class FakeClient:
        def __init__(self, uri, **kwargs):
            opened.append((uri, kwargs))

        def __getitem__(self, name):
            return {"ledger": f"{name}.ledger"}

    monkeypatch.setattr(services_module, "MongoClient", FakeClient)
    services = build_services(make_settings(mongo_uri_project="mongodb://ledger.invalid"))
    assert opened == [("mongodb://ledger.invalid", MONGO_OPTIONS)]
    assert isinstance(services.ledger, MongoLedger)


def test_the_mongo_options_are_pymongos_own():
    client = MongoClient("mongodb://ledger.invalid", connect=False, **MONGO_OPTIONS)
    try:
        assert client.options.codec_options.tz_aware
        assert client.options.server_selection_timeout == 3.0
        assert client.options.timeout == 5.0  # every operation, server selection included
    finally:
        client.close()


def test_the_signer_uses_the_state_secret_or_a_random_key(caplog):
    state = ConversationState()
    token = build_services(make_settings()).signer.sign_state(state)
    assert build_services(make_settings()).signer.verify_state(token, max_bytes=10_000) == state

    keyless = make_settings(state_secret=None)
    with caplog.at_level("WARNING"):
        first, second = build_services(keyless), build_services(keyless)
    assert "STATE_SECRET" in caplog.text
    assert first.signer.verify_state(first.signer.sign_state(state), max_bytes=10_000) == state
    assert first.signer.sign_state(state) != second.signer.sign_state(state)


def test_the_fallbacks_are_warned_about(caplog):
    with caplog.at_level("WARNING"):
        build_services(make_settings())
    for name in ("OPENROUTER_API_KEY", "MONGO_URI_PROJECT", "fixture"):
        assert name in caplog.text


def test_build_services_wires_the_color_tables(tmp_path, caplog):
    color = fixture_colors()[0]
    path, missing = tmp_path / "colors.jsonl", tmp_path / "missing.jsonl"
    path.write_text(color.model_dump_json() + "\n", encoding="utf-8")
    services = build_services(make_settings(color_tables=[missing, path]))
    assert isinstance(services.colors, ColorTable)
    assert services.colors.get(color.product_id) == color
    with caplog.at_level("WARNING"):
        assert build_services(make_settings(color_tables=[missing])).colors is None
    assert "missing.jsonl" in caplog.text


def test_an_unusable_profile_url_leaves_partners_off_with_a_warning(caplog):
    example = "https://shopify.dev/ucp/agent-profiles/examples/basic.json"
    for url in (example, "http://example.test/profile"):
        with caplog.at_level("WARNING"):
            services = build_services(make_settings(partner_profile_url=url))
        assert services.partner_catalog is None and not services.partners_wired
        assert "PARTNER_PROFILE_URL" in caplog.text and "partner search stays off" in caplog.text
        assert url not in caplog.text
        caplog.clear()


# --- the retriever (F44) -----------------------------------------------------------------------

URI_A, URI_B = "mongodb://cluster-a.invalid/?x=secret-a", "mongodb://cluster-b.invalid/?x=secret-b"
BAD_URI_B = "mongodb://adsp-api:p@ss-secret-b@cluster-b.invalid/"  # an unescaped @: malformed
BAD_PORTS_B = (  # pymongo raises a plain ValueError for these
    "mongodb://adsp-api:secret-b@cluster-b.invalid:abc/",
    "mongodb://adsp-api:secret-b@cluster-b.invalid:99999/",
    "mongodb://adsp-api:secret-b@cluster-b.invalid:/",
)
VOYAGE_KEY = "pa-test-voyage-key-0123456789"


class FakeClient:
    """`MongoClient` over the fake databases each connection string reaches (`servers`)."""

    def __init__(self, servers, opened, uri, **options):
        self.uri, self.options, self.closed = uri, options, False
        self._dbs = servers.setdefault(uri, {})
        opened.append(self)

    def __getitem__(self, name):
        return self._dbs.setdefault(name, FakeDatabase(name))

    def close(self):
        self.closed = True


class RecordingAtlas:
    """Stands in for `AtlasRetriever`: keeps what it was built with, finds nothing."""

    def __init__(self, dbs, embedder, *, floors=None):
        self.dbs, self.embedder, self.floors = dict(dbs), embedder, floors

    def search(self, request):
        return []

    def facets(self, request):
        return []

    def get_products(self, ids):
        return []


@dataclass
class Atlas:
    servers: dict
    opened: list
    connects: list  # the timeout of each Voyage client built
    voyage: list  # what each Voyage request was sent

    def settings(self, **overrides):
        configured = {
            "voyage_api_key": VOYAGE_KEY,
            "mongo_uri_project": URI_A,
            "mongo_uri_extended": URI_B,
        }
        return make_settings(**{**configured, **overrides})

    def build(self, project=None, extended=None, ledger=None, **overrides):
        self.servers[URI_A] = {DB_PROJECT: project or catalog_db(DB_PROJECT)}
        self.servers[URI_B] = {DB_EXTENDED: extended or catalog_db(DB_EXTENDED)}
        return build_services(self.settings(**overrides), ledger=ledger)


@pytest.fixture(autouse=True)
def _not_on_cloud_run(monkeypatch):
    """Cloud Run sets K_SERVICE, which makes `auto` mean `atlas`; these tests run off it unless
    they set it themselves."""
    monkeypatch.delenv("K_SERVICE", raising=False)


@pytest.fixture
def atlas(monkeypatch) -> Atlas:
    kit = Atlas(servers={}, opened=[], connects=[], voyage=[])

    def connector(key):
        assert key.get_secret_value() == VOYAGE_KEY

        def connect(timeout_s):
            kit.connects.append(timeout_s)
            return SimpleNamespace(multimodal_embed=embed)

        return connect

    def embed(**kwargs):
        kit.voyage.append(kwargs)
        dim = kwargs["output_dimension"]
        return SimpleNamespace(embeddings=[[0.5] * dim], text_tokens=6, image_pixels=0)

    def mongo_client(uri, **options):
        if uri == BAD_URI_B or uri in BAD_PORTS_B:  # pymongo's own parser refuses it, offline
            return MongoClient(uri, connect=False, **options)
        return FakeClient(kit.servers, kit.opened, uri, **options)

    monkeypatch.setattr(services_module, "MongoClient", mongo_client)
    monkeypatch.setattr(services_module, "AtlasRetriever", RecordingAtlas)
    monkeypatch.setattr(services_module, "_voyage_connector", connector)
    return kit


def _no_secrets(*texts: str) -> None:
    for text in texts:
        for secret in (URI_A, URI_B, "secret-a", "secret-b", VOYAGE_KEY):
            assert secret not in text


def test_atlas_answers_once_configured_and_built(atlas, caplog):
    with caplog.at_level("WARNING"):  # the summary line shows under uvicorn's default logging
        services = atlas.build()
    assert services.retriever_kind == "atlas"
    assert services.live_catalogs == ("project-2020", "extended-2023")
    guard = services.retriever
    assert isinstance(guard, CatalogGuard) and isinstance(guard.inner, RecordingAtlas)
    assert guard.inner.floors == SEARCH_FLOORS  # F44: only the sorted-search limit
    a, b = atlas.opened
    assert (a.uri, b.uri) == (URI_A, URI_B)
    assert a.options == MONGO_OPTIONS and b.options == MONGO_OPTIONS and not b.closed
    assert guard.inner.dbs == {
        "project-2020": atlas.servers[URI_A][DB_PROJECT],
        "extended-2023": atlas.servers[URI_B][DB_EXTENDED],
    }
    embedder = guard.inner.embedder
    # Query vectors are reused within a tool job (an empty search widened without a filter).
    assert isinstance(embedder, ReusedQueryEmbeddings)
    assert isinstance(embedder.inner, VoyageEmbedder)
    assert (embedder.model, embedder.dim) == ("voyage-multimodal-3.5", 1024)
    # The ledger shares cluster A's client, and each query embedding lands in it at $0.
    assert len(embedder.embed_query("a cheap bike helmet")) == 1024
    assert atlas.connects == [5.0] and atlas.voyage[0]["input_type"] == "query"
    [entry] = atlas.servers[URI_A][DB_LIVE]["ledger"].inserted
    assert (entry["provider"], entry["cost_source"], entry["input_tokens"]) == ("voyage", "free", 6)
    assert "retriever: atlas" in caplog.text and "extended-2023 (3 products" in caplog.text
    _no_secrets(caplog.text)


def test_a_given_ledger_takes_every_metered_call_and_no_mongo_ledger_is_opened(atlas):
    given = InMemoryLedger()
    settings = atlas.settings(openrouter_api_key="sk-test")
    services = atlas.build(ledger=given, openrouter_api_key="sk-test")
    assert services.ledger is given and services.retriever_kind == "atlas"
    # Cluster A is opened for the catalog alone: its live database (the ledger) is never touched.
    assert [client.uri for client in atlas.opened] == [URI_A, URI_B]
    assert DB_LIVE not in atlas.servers[URI_A]
    # Each turn's chat client and the Voyage query client record into the given ledger.
    assert services.turn_client(settings, "trace-eval")._ledger is given
    voyage = services.retriever.inner.embedder.inner._client
    assert isinstance(voyage, MeteredVoyageClient) and voyage._ledger is given
    services.retriever.inner.embedder.embed_query("a cheap bike helmet")
    [entry] = given.entries
    assert entry.provider == "voyage" and DB_LIVE not in atlas.servers[URI_A]
    # With the fixture catalogs, no Mongo connection at all, even with MONGO_URI_PROJECT set.
    opened = len(atlas.opened)
    assert atlas.build(ledger=given, retriever="fixture").ledger is given
    assert len(atlas.opened) == opened


def test_without_a_given_ledger_the_ledger_is_on_cluster_a(atlas):
    services = atlas.build()
    assert isinstance(services.ledger, MongoLedger) and DB_LIVE in atlas.servers[URI_A]
    assert [client.uri for client in atlas.opened] == [URI_A, URI_B]  # one client for cluster A


def test_the_query_embedding_takes_the_index_dimension(atlas):
    services = atlas.build(
        project=catalog_db(DB_PROJECT, dim=512), extended=catalog_db(DB_EXTENDED, dim=512)
    )
    assert services.retriever.inner.embedder.dim == 512
    assert services.live_catalogs == ("project-2020", "extended-2023")


def test_the_query_settings_reach_the_voyage_client(atlas):
    services = atlas.build(voyage_query_timeout_s=2.5)
    services.retriever.inner.embedder.embed_query("helmet")
    assert atlas.connects == [2.5]


@pytest.mark.parametrize("mode", ["auto", "atlas"])
def test_a_project_catalog_that_cant_serve_stops_the_process(atlas, mode):
    with pytest.raises(RetrieverStartupError) as raised:
        atlas.build(project=catalog_db(DB_PROJECT, products=0), retriever=mode)
    message = str(raised.value)
    assert f"RETRIEVER={mode}" in message and "set RETRIEVER=fixture" in message
    assert "adsp32027_project.products is empty or missing" in message
    _no_secrets(message)


def test_an_extended_range_that_isnt_built_stays_out_with_a_clear_tool_error(atlas, caplog):
    with caplog.at_level("WARNING"):
        services = atlas.build(extended=catalog_db(DB_EXTENDED, products=0))
    assert services.retriever_kind == "atlas" and services.live_catalogs == ("project-2020",)
    assert list(services.retriever.inner.dbs) == ["project-2020"]
    assert atlas.opened[1].closed  # cluster B's client isn't kept
    assert "the extended range is unavailable" in caplog.text
    assert "adsp32027_extended.products is empty or missing" in caplog.text
    _no_secrets(caplog.text)
    extended = SearchFilters(catalogs=["extended-2023"])
    with pytest.raises(RetrievalUnavailable) as raised:
        services.retriever.search(SearchRequest(text="echo dot", filters=extended))
    assert str(raised.value) == EXTENDED_UNAVAILABLE
    assert services.retriever.search(SearchRequest(text="echo dot")) == []  # the project: fine


def test_no_extended_connection_string_leaves_the_project_catalog_alone(atlas, caplog):
    with caplog.at_level("WARNING"):
        services = atlas.build(mongo_uri_extended=None)
    assert services.live_catalogs == ("project-2020",)
    assert [client.uri for client in atlas.opened] == [URI_A]
    assert "MONGO_URI_EXTENDED is not set" in caplog.text


def test_a_malformed_extended_connection_string_leaves_the_project_catalog_alone(atlas, caplog):
    with caplog.at_level("WARNING"):
        services = atlas.build(mongo_uri_extended=BAD_URI_B)
    assert services.retriever_kind == "atlas" and services.live_catalogs == ("project-2020",)
    assert "MONGO_URI_EXTENDED is not usable (InvalidURI)" in caplog.text
    assert "p@ss" not in caplog.text and "ss-secret-b" not in caplog.text
    _no_secrets(caplog.text)


@pytest.mark.parametrize("bad_port", BAD_PORTS_B)
def test_an_extended_connection_string_with_a_bad_port_leaves_the_project_catalog_alone(
    atlas, caplog, bad_port
):
    with caplog.at_level("WARNING"):
        services = atlas.build(mongo_uri_extended=bad_port)
    assert services.retriever_kind == "atlas" and services.live_catalogs == ("project-2020",)
    assert "MONGO_URI_EXTENDED is not usable (ValueError)" in caplog.text
    _no_secrets(caplog.text)
    assert bad_port not in caplog.text


def test_an_extended_index_at_another_dimension_stays_out(atlas, caplog):
    with caplog.at_level("WARNING"):
        services = atlas.build(extended=catalog_db(DB_EXTENDED, dim=512))
    assert services.live_catalogs == ("project-2020",)
    assert services.retriever.inner.embedder.dim == 1024
    assert "built for 512 dimensions and the project catalog's for 1024" in caplog.text


def test_retriever_fixture_forces_the_fixture_catalogs(atlas, caplog):
    with caplog.at_level("WARNING"):
        services = atlas.build(retriever="fixture")
    assert services.retriever_kind == "fixture"
    assert services.live_catalogs == ("project-2020", "extended-2023")
    assert not isinstance(services.retriever, CatalogGuard)
    assert [client.uri for client in atlas.opened] == [URI_A]  # the ledger's, never probed
    assert "RETRIEVER=fixture" in caplog.text
    # Even when the index is missing, which would otherwise stop the process.
    broken = catalog_db(DB_PROJECT, products=0)
    assert atlas.build(project=broken, retriever="fixture").retriever_kind == "fixture"


def test_retriever_atlas_refuses_to_start_without_its_pieces(atlas):
    with pytest.raises(RetrieverStartupError) as raised:
        build_services(make_settings(retriever="atlas"))
    message = str(raised.value)
    assert "VOYAGE_API_KEY is not set" in message and "MONGO_URI_PROJECT is not set" in message
    assert "set RETRIEVER=fixture" in message


def test_on_cloud_run_auto_means_atlas(atlas, monkeypatch, caplog):
    monkeypatch.setenv("K_SERVICE", "nack-api")
    for settings in (make_settings(mongo_uri_project=URI_A), make_settings()):
        with pytest.raises(RetrieverStartupError) as raised:
            build_services(settings)
        message = str(raised.value)
        assert message.startswith("RETRIEVER=auto on Cloud Run needs Atlas, but ")
        assert "VOYAGE_API_KEY is not set" in message and "set RETRIEVER=fixture" in message
        _no_secrets(message)
    with caplog.at_level("WARNING"):
        assert atlas.build().retriever_kind == "atlas"  # configured: Atlas, as anywhere
    assert "K_SERVICE is set" in caplog.text
    # fixture stays an explicit, visible override
    assert build_services(make_settings(retriever="fixture")).retriever_kind == "fixture"


def test_auto_without_its_pieces_falls_back_with_a_warning(atlas, caplog):
    with caplog.at_level("WARNING"):
        services = build_services(make_settings(mongo_uri_project=URI_A))
    assert services.retriever_kind == "fixture"
    assert "VOYAGE_API_KEY is not set" in caplog.text and "fixture catalogs" in caplog.text
    _no_secrets(caplog.text)


def test_a_stub_atlas_retriever_is_never_used(atlas, monkeypatch, caplog):
    @stub
    class StubAtlas:
        def __init__(self, dbs, embedder):
            raise AssertionError("a stub retriever class must never be built")

    monkeypatch.setattr(services_module, "AtlasRetriever", StubAtlas)
    with caplog.at_level("WARNING"):
        assert atlas.build().retriever_kind == "fixture"
    assert "AtlasRetriever is still a stub" in caplog.text
    with pytest.raises(RetrieverStartupError, match="still a stub"):
        atlas.build(retriever="atlas")


def test_the_real_atlas_retriever_class_takes_the_wiring(atlas, monkeypatch):
    monkeypatch.setattr(services_module, "AtlasRetriever", AtlasRetriever)
    services = atlas.build()
    assert isinstance(services.retriever.inner, AtlasRetriever)
    assert services.retriever_kind == "atlas"


def test_the_live_retriever_uses_only_the_sorted_search_limit():
    # F44: the measured relevance floors stay off until re-measured for the current fields.
    from nackshop.agent.services import SEARCH_FLOORS
    from nackshop.retrieval.search import Floors

    assert SEARCH_FLOORS == Floors(sorted_within=0.05)
