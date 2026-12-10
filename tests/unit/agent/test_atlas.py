"""The real retriever's wiring (F44): the startup probe of a catalog's database, the guard that
refuses catalogs that aren't live, and the metered query-time Voyage client. Fakes only: no
Voyage, no Atlas (the probe's run against a real build is in `test_atlas_local.py`)."""

from types import SimpleNamespace

import pytest
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError

from nackshop.agent import atlas
from nackshop.agent.atlas import (
    EXTENDED_UNAVAILABLE,
    MIN_ATTEMPT_S,
    RETRY_BACKOFF_S,
    VOYAGE_UNAVAILABLE,
    CatalogGuard,
    MeteredVoyageClient,
    RetrievalUnavailable,
    VoyageUnavailable,
    probe_catalog,
    tool_scope,
)
from nackshop.contracts.retrieval import FacetRequest, SearchFilters, SearchRequest
from nackshop.ledger.metered import Meter
from nackshop.ledger.store import InMemoryLedger
from nackshop.retrieval.embedder import RETRYABLE_ERRORS, VoyageEmbedder
from nackshop.retrieval.schema import VECTORS
from nackshop.testing.fixtures import fixture_image
from nackshop.testing.services import fixture_retriever
from tests.unit.agent.conftest import catalog_db, keyword_index, vector_index

# --- probe_catalog -----------------------------------------------------------------------------


def test_a_built_catalog_is_live_at_its_index_dimension():
    status = probe_catalog(catalog_db(dim=512, products=5), "project-2020")
    assert status.live and status.reason is None
    assert (status.dim, status.products) == (512, 5)
    assert status.describe() == "project-2020 (5 products, 512 dimensions)"


@pytest.mark.parametrize(
    ("db", "says"),
    [
        (catalog_db(products=0), "adsp32027_project.products is empty or missing"),
        (catalog_db(vectors=False), "adsp32027_project.vectors is empty or missing"),
        (catalog_db(vector=[]), "adsp32027_project.vectors has no search index 'vector'"),
        (catalog_db(keyword=[]), "adsp32027_project.products has no search index 'keyword'"),
        (
            catalog_db(vector=[vector_index(queryable=False, status="BUILDING")]),
            "search index 'vector' on adsp32027_project.vectors isn't queryable (status BUILDING)",
        ),
        (
            catalog_db(keyword=[keyword_index(queryable=False, status="FAILED")]),
            "isn't queryable (status FAILED)",
        ),
        (catalog_db(vector=[vector_index(path="elsewhere")]), "has no vector field"),
        (
            catalog_db(dim=1024, stored_dim=512),
            "is built for 1024 dimensions, but a stored vector has 512",
        ),
    ],
)
def test_a_catalog_that_cant_serve_says_why(db, says):
    status = probe_catalog(db, "project-2020")
    assert not status.live and says in status.reason
    assert status.describe().startswith("project-2020 unavailable: ")


def test_a_float_vector_stored_as_an_array_counts_too():
    db = catalog_db(dim=4)
    db[VECTORS].docs = [{"_id": "x:text", "embedding": [0.1, 0.2, 0.3, 0.4]}]
    assert probe_catalog(db, "project-2020").live


def test_an_unreachable_database_names_the_error_type_only():
    error = ServerSelectionTimeoutError("cluster-a.example.mongodb.net:27017: timed out")
    status = probe_catalog(catalog_db(error=error), "extended-2023")
    assert not status.live
    assert status.reason == "adsp32027_project could not be read (ServerSelectionTimeoutError)"
    assert "example.mongodb.net" not in status.reason


def test_a_refused_operation_keeps_the_servers_message():
    errmsg = "not authorized on adsp32027_project to execute command"
    for error in (
        OperationFailure(errmsg, code=13, details={"ok": 0, "errmsg": errmsg, "code": 13}),
        OperationFailure(errmsg, code=13),
    ):
        status = probe_catalog(catalog_db(error=error), "project-2020")
        expected = f"adsp32027_project could not be read (OperationFailure 13: {errmsg})"
        assert status.reason == expected


# --- CatalogGuard ------------------------------------------------------------------------------


def test_the_guard_serves_live_catalogs_and_refuses_the_others():
    guard = CatalogGuard(fixture_retriever(), ["project-2020"])
    project = SearchFilters(catalogs=["project-2020"])
    assert guard.search(SearchRequest(text="helmet", filters=project))
    assert guard.facets(FacetRequest(field="category", filters=project))
    for catalogs in (["extended-2023"], ["project-2020", "extended-2023"]):
        filters = SearchFilters(catalogs=catalogs)
        with pytest.raises(RetrievalUnavailable) as raised:
            guard.search(SearchRequest(text="helmet", filters=filters))
        assert str(raised.value) == EXTENDED_UNAVAILABLE
        with pytest.raises(RetrievalUnavailable):
            guard.facets(FacetRequest(field="brand", filters=filters))


def test_the_guard_passes_get_products_through():
    inner = fixture_retriever()
    hit = inner.search(SearchRequest(text="helmet"))[0]
    guard = CatalogGuard(inner, [])
    assert [record.id for record in guard.get_products([hit.product_id])] == [hit.product_id]
    with pytest.raises(RetrievalUnavailable, match="project-2020 catalog isn't available"):
        guard.search(SearchRequest(text="helmet"))


# --- MeteredVoyageClient -----------------------------------------------------------------------


class RateLimitError(Exception):
    """Named like voyageai's: the embedder and the client match errors by class name."""


class AuthenticationError(Exception):
    pass


class ServerError(Exception):
    pass


class APIError(Exception):
    pass


class FakeVoyage:
    """Plays `outcomes` in order: a result, or an exception to raise."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls: list[dict] = []

    def multimodal_embed(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def answer(n=1, *, tokens=7, pixels=0, dim=4):
    return SimpleNamespace(embeddings=[[0.5] * dim] * n, text_tokens=tokens, image_pixels=pixels)


class Kit:
    def __init__(self, outcomes, *, retries=1, timeout_s=5.0, ledger=None):
        self.voyage = FakeVoyage(outcomes)
        self.timeouts: list[float] = []
        self.sleeps: list[float] = []
        self.ledger = ledger if ledger is not None else InMemoryLedger()
        self.client = MeteredVoyageClient(
            self.connect,
            self.ledger,
            timeout_s=timeout_s,
            retries=retries,
            sleep=self.sleeps.append,
        )

    def connect(self, timeout_s):
        self.timeouts.append(timeout_s)
        return self.voyage

    def embed(self, **kwargs):
        return self.client.multimodal_embed(
            inputs=[["a cheap bike helmet"]], model="voyage-multimodal-3.5", **kwargs
        )


def test_each_answered_request_is_one_free_ledger_entry():
    kit = Kit([answer(tokens=9, pixels=0)])
    assert kit.embed(input_type="query").text_tokens == 9
    [entry] = kit.ledger.entries
    assert (entry.who, entry.purpose, entry.provider) == ("retrieval", "query_embedding", "voyage")
    assert (entry.model, entry.input_tokens, entry.pixels) == ("voyage-multimodal-3.5", 9, 0)
    assert (entry.cost_usd, entry.cost_source, entry.trace_id) == (0.0, "free", None)
    assert kit.timeouts == [5.0] and kit.sleeps == []


def test_inside_a_tool_scope_the_entry_joins_the_turns_meter():
    kit, meter = Kit([answer(tokens=0, pixels=1_048_576)]), Meter("trace-7")
    with tool_scope(meter, atlas._monotonic() + 15.0):
        kit.embed(input_type="document")
    [entry] = meter.entries
    assert entry.trace_id == "trace-7" and entry.pixels == 1_048_576
    assert kit.ledger.entries == [entry]
    with tool_scope(meter, None):  # no deadline: the configured timeout
        kit.voyage.outcomes.append(answer())
        kit.embed(input_type="query")
    assert kit.timeouts[-1] == 5.0 and len(meter.entries) == 2


def test_a_rate_limit_is_retried_once_after_a_short_pause():
    kit = Kit([RateLimitError("slow down"), answer()])
    kit.embed(input_type="query")
    assert len(kit.voyage.calls) == 2 and kit.sleeps == [RETRY_BACKOFF_S]
    assert len(kit.ledger.entries) == 1


def test_a_second_failure_gives_up_with_an_error_the_embedder_wont_retry():
    kit = Kit([RateLimitError("slow down"), RateLimitError("still slow")])
    with pytest.raises(VoyageUnavailable) as raised:
        kit.embed(input_type="query")
    assert str(raised.value) == VOYAGE_UNAVAILABLE
    assert type(raised.value).__name__ not in RETRYABLE_ERRORS
    assert isinstance(raised.value.__cause__, RateLimitError)
    assert len(kit.voyage.calls) == 2 and kit.ledger.entries == []


def test_no_retries_gives_up_after_the_first_failure():
    kit = Kit([RateLimitError("slow down")], retries=0)
    with pytest.raises(VoyageUnavailable):
        kit.embed(input_type="query")
    assert len(kit.voyage.calls) == 1 and kit.sleeps == []


@pytest.mark.parametrize("error", [ServerError("HTTP 500"), APIError("unreadable response")])
def test_a_voyage_server_error_is_unavailable_at_once(error):
    kit = Kit([error, answer()])
    with pytest.raises(VoyageUnavailable) as raised:
        kit.embed(input_type="query")
    assert str(raised.value) == VOYAGE_UNAVAILABLE and raised.value.__cause__ is error
    assert len(kit.voyage.calls) == 1 and kit.sleeps == []


def test_an_error_that_isnt_transient_is_raised_as_it_is():
    kit = Kit([AuthenticationError("bad key")])
    with pytest.raises(AuthenticationError):
        kit.embed(input_type="query")
    assert len(kit.voyage.calls) == 1 and kit.sleeps == []


def test_each_attempt_fits_what_is_left_of_the_tools_budget(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(atlas, "_monotonic", lambda: now[0])
    kit = Kit([answer()])
    with tool_scope(Meter("t"), 103.0):
        kit.embed(input_type="query")
    assert kit.timeouts == [3.0]  # 3 s left, under the 5 s per attempt

    late = Kit([answer()])
    with tool_scope(Meter("t"), 100.0 + MIN_ATTEMPT_S / 2), pytest.raises(VoyageUnavailable):
        late.embed(input_type="query")
    assert late.voyage.calls == []  # too little time left to start


def test_no_retry_starts_without_time_for_it(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(atlas, "_monotonic", lambda: now[0])
    kit = Kit([RateLimitError("slow down"), answer()])
    kit.client._sleep = lambda seconds: now.__setitem__(0, now[0] + 4.0)  # the attempt + pause
    with tool_scope(Meter("t"), 104.5), pytest.raises(VoyageUnavailable):
        kit.embed(input_type="query")
    assert len(kit.voyage.calls) == 1


def test_a_ledger_that_fails_never_fails_the_embedding(caplog):
    class BrokenLedger(InMemoryLedger):
        def record(self, entry):
            raise RuntimeError("ledger down")

    kit = Kit([answer()], ledger=BrokenLedger())
    with caplog.at_level("WARNING"):
        assert kit.embed(input_type="query").embeddings
    assert "could not record a voyage-multimodal-3.5 call" in caplog.text


def test_the_embedders_own_retry_loop_never_runs():
    """VoyageEmbedder retries a rate limit up to 8 times with pauses of up to 60 s; behind this
    client a query makes at most two attempts and the embedder never pauses."""

    def no_pause(seconds):
        raise AssertionError(f"the embedder paused {seconds} s")

    kit = Kit([RateLimitError("1"), RateLimitError("2"), RateLimitError("3")])
    embedder = VoyageEmbedder(dim=4, client=kit.client, sleep=no_pause)
    with pytest.raises(VoyageUnavailable):
        embedder.embed_query("a cheap bike helmet")
    assert len(kit.voyage.calls) == 2


def test_the_embedder_queries_text_and_photos_through_the_meter():
    kit = Kit([answer(tokens=5), answer(tokens=0, pixels=640_000)])
    embedder = VoyageEmbedder(dim=4, client=kit.client)
    meter = Meter("trace-9")
    with tool_scope(meter, None):
        assert len(embedder.embed_query("helmet")) == 4
        assert len(embedder.embed_images([fixture_image("project-2020", "B01MYTOKV8")])) == 1
    assert [call["input_type"] for call in kit.voyage.calls] == ["query", "document"]
    assert all(call["output_dimension"] == 4 for call in kit.voyage.calls)
    assert [(e.input_tokens, e.pixels) for e in meter.entries] == [(5, 0), (0, 640_000)]


# --- ReusedQueryEmbeddings ---------------------------------------------------------------------


class CountingEmbedder:
    """An `Embedder` that counts each call and returns a vector naming the call."""

    model = "fake"
    dim = 2

    def __init__(self):
        self.calls: list[tuple[str, int]] = []

    def embed_query(self, text):
        self.calls.append(("query", 1))
        return [float(len(text)), float(len(self.calls))]

    def embed_images(self, images):
        self.calls.append(("images", len(images)))
        return [[float(len(image)), float(len(self.calls))] for image in images]

    def embed_documents(self, texts):
        self.calls.append(("documents", len(texts)))
        return [[0.0, 0.0] for _ in texts]


def test_a_query_is_embedded_once_per_tool_scope_and_reused_in_its_workers():
    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    from nackshop.agent.atlas import ReusedQueryEmbeddings
    from nackshop.contracts.retrieval import Embedder

    inner = CountingEmbedder()
    embedder = ReusedQueryEmbeddings(inner)
    assert isinstance(embedder, Embedder) and (embedder.model, embedder.dim) == ("fake", 2)
    photo = fixture_image("project-2020", "B01MYTOKV8")
    with tool_scope(Meter("t"), None):
        first, image = embedder.embed_query("helmet"), embedder.embed_images([photo])[0]

        def both():
            return embedder.embed_query("helmet"), embedder.embed_images([photo])

        with ThreadPoolExecutor(4) as pool:  # the widened searches' workers share the scope
            # Each context is copied where the work is handed out, as `_search_each` does.
            futures = [pool.submit(contextvars.copy_context().run, both) for _ in range(4)]
            again = [future.result() for future in futures]
        assert all(query == first and images == [image] for query, images in again)
        first.append(99.0)  # a caller changing its copy changes nothing kept
        assert embedder.embed_query("helmet") == [6.0, 1.0]
        embedder.embed_query("bike")  # another text is embedded
        embedder.embed_documents(["a", "b"])  # documents are never reused
        embedder.embed_documents(["a", "b"])
    assert inner.calls == [("query", 1), ("images", 1), ("query", 1), ("documents", 2)] + [
        ("documents", 2)
    ]


def test_outside_a_tool_scope_or_in_another_scope_nothing_is_reused():
    from nackshop.agent.atlas import ReusedQueryEmbeddings

    inner = CountingEmbedder()
    embedder = ReusedQueryEmbeddings(inner)
    embedder.embed_query("helmet")
    embedder.embed_query("helmet")
    with tool_scope(None, None):
        embedder.embed_query("helmet")
    with tool_scope(None, None):  # the next tool job embeds its own
        embedder.embed_query("helmet")
        embedder.embed_images([b"a", b"b"])  # several photos at once: as asked
        embedder.embed_images([b"a", b"b"])
    assert inner.calls == [("query", 1)] * 4 + [("images", 2)] * 2
