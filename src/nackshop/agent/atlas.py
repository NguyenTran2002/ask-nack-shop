"""The real store search, wired into the agent (F44): the Retrieval seat's `AtlasRetriever` over the
catalogs whose index is built, with query embeddings that fit a tool call and are metered.

- `probe_catalog`: whether one catalog's database can serve searches (products, vectors, and both
  search indexes queryable) and the dimension its vector index was built at (`numDimensions`,
  checked against one stored vector). The query embedder is built at that dimension, so it always
  matches the index; nothing else records it.
- `CatalogGuard`: a `Retriever` that refuses a search or a facet count naming a catalog that isn't
  live with `RetrievalUnavailable` (a clear tool error for the model), never an empty result.
- `MeteredVoyageClient`: what `VoyageEmbedder` calls in place of `voyageai.Client`. One attempt at
  `voyage_query_timeout_s`, at most `voyage_query_retries` (one) more, both inside the running
  tool's budget; then `VoyageUnavailable`, which the embedder's own retry loop never retries (its
  name is not one of `RETRYABLE_ERRORS`). A Voyage server error (`SERVER_ERRORS`) is
  `VoyageUnavailable` at once; key and request errors stay as raised. Each answered request is one
  ledger entry at $0
  (`free`: Voyage's free allowance, Section 9), also on the turn's meter inside a tool scope.
- `tool_scope`: the agent opens it around each tool job, on the job's worker thread, so a query
  embedding knows its turn's meter and the tool's deadline.
- `ReusedQueryEmbeddings`: the query embedder `AtlasRetriever` calls. Inside one tool scope, the
  same query text or shopper's photo is embedded once and its vector reused, so an empty search
  widened without a filter (`nackshop.agent.tools`) searches again without re-embedding. The
  vectors live only as long as the tool job's scope; outside a scope it embeds as asked.

Nothing here logs a key, a connection string or a shopper's query.
"""

import hashlib
import logging
import time
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import UTC, datetime
from typing import Any

from bson.binary import Binary
from pymongo.collection import Collection as MongoCollection
from pymongo.database import Database
from pymongo.errors import OperationFailure, PyMongoError

from nackshop.contracts.ledger import Ledger, LedgerEntry
from nackshop.contracts.products import Catalog, ProductRecord
from nackshop.contracts.retrieval import (
    Embedder,
    FacetCount,
    FacetRequest,
    Hit,
    Retriever,
    SearchFilters,
    SearchRequest,
)
from nackshop.ledger.metered import Meter
from nackshop.retrieval.embedder import RETRYABLE_ERRORS
from nackshop.retrieval.schema import KEYWORD_INDEX, PRODUCTS, VECTOR_INDEX, VECTORS

log = logging.getLogger(__name__)

_monotonic = time.monotonic  # module-level so tests can move the clock

EMBEDDING_PATH = "embedding"  # the vector field `AtlasRetriever` queries
MIN_ATTEMPT_S = 1.0  # an embedding attempt with less of the tool's budget left isn't started
# Voyage server-side failures (HTTP 500, an unreadable response): unavailable, but not retried.
# Request and key errors (InvalidRequestError, AuthenticationError, ...) stay as they are.
SERVER_ERRORS = frozenset({"ServerError", "APIError"})
RETRY_BACKOFF_S = 0.5

EXTENDED_UNAVAILABLE = (
    "The extended range isn't available right now. Search the project catalog alone "
    '(catalogs ["project-2020"]); if it has nothing suitable, tell the shopper the extended '
    "range can't be searched at the moment."
)
VOYAGE_UNAVAILABLE = (
    "Search is unavailable for a moment: the embedding service didn't answer in time. Try the "
    "search once more, or answer without it."
)


class RetrievalUnavailable(RuntimeError):
    """A store tool can't run right now. The message is written for the model (the agent returns
    it as the tool's error) and holds no configured value."""


class VoyageUnavailable(RetrievalUnavailable):
    """A query embedding got no answer from Voyage within its attempts or the tool's budget."""


class RetrieverStartupError(RuntimeError):
    """Real store search is asked for but can't serve: the process must not start. The message
    says what is wrong and how to start anyway (RETRIEVER=fixture); it holds no configured value."""


# --- startup checks ----------------------------------------------------------------------------


@dataclass(frozen=True)
class CatalogStatus:
    """What `probe_catalog` found in one catalog's database."""

    catalog: Catalog
    live: bool
    reason: str | None = None  # why it can't serve, when it can't
    dim: int | None = None  # the vector index's dimensions
    products: int = 0

    def describe(self) -> str:
        if self.live:
            return f"{self.catalog} ({self.products:,} products, {self.dim:,} dimensions)"
        return f"{self.catalog} unavailable: {self.reason}"


def probe_catalog(db: Database, catalog: Catalog) -> CatalogStatus:
    """Whether `db` (one catalog's database, as `build_index` loads it) can serve searches: its
    products and vectors are there, its vector and keyword search indexes are queryable, and the
    vector index's dimensions match a stored vector's. A few reads, no embedding, no write."""
    where = db.name

    def down(reason: str) -> CatalogStatus:
        return CatalogStatus(catalog=catalog, live=False, reason=reason)

    try:
        products = db[PRODUCTS].estimated_document_count()
        if products == 0:
            return down(f"{where}.{PRODUCTS} is empty or missing (the index isn't built)")
        stored = db[VECTORS].find_one({}, {EMBEDDING_PATH: 1})
        if stored is None:
            return down(f"{where}.{VECTORS} is empty or missing (the index isn't built)")
        vector_index = _search_index(db[VECTORS], VECTOR_INDEX)
        keyword_index = _search_index(db[PRODUCTS], KEYWORD_INDEX)
    except PyMongoError as error:
        return down(f"{where} could not be read ({mongo_error_text(error)})")

    for index, collection, name in (
        (vector_index, VECTORS, VECTOR_INDEX),
        (keyword_index, PRODUCTS, KEYWORD_INDEX),
    ):
        if index is None:
            return down(f"{where}.{collection} has no search index {name!r}")
        if not index.get("queryable"):
            return down(
                f"search index {name!r} on {where}.{collection} isn't queryable "
                f"(status {index.get('status')})"
            )
    dim = _index_dimensions(vector_index)
    if dim is None:
        return down(f"search index {VECTOR_INDEX!r} on {where}.{VECTORS} has no vector field")
    stored_dim = _vector_length(stored.get(EMBEDDING_PATH))
    if stored_dim != dim:
        return down(
            f"search index {VECTOR_INDEX!r} on {where}.{VECTORS} is built for {dim} dimensions, "
            f"but a stored vector has {stored_dim}"
        )
    return CatalogStatus(catalog=catalog, live=True, dim=dim, products=products)


def _search_index(collection: MongoCollection, name: str) -> dict | None:
    return next(iter(collection.list_search_indexes(name)), None)


def _index_dimensions(index: dict) -> int | None:
    """`numDimensions` of the index definition's vector field on `EMBEDDING_PATH`."""
    for field in (index.get("latestDefinition") or {}).get("fields") or []:
        if field.get("type") == "vector" and field.get("path") == EMBEDDING_PATH:
            try:
                return int(field["numDimensions"])
            except (KeyError, TypeError, ValueError):
                return None
    return None


def _vector_length(value: Any) -> int | None:
    """The length of a stored vector: a BSON vector (8-bit or float) or a plain array."""
    if isinstance(value, Binary):
        try:
            return len(value.as_vector().data)
        except (ValueError, TypeError):
            return None
    return len(value) if isinstance(value, list) else None


def mongo_error_text(error: Exception) -> str:
    """A database error, safe to log: the server's message for a refused operation, else the
    error's type only (connection errors and URI errors can name hosts)."""
    if isinstance(error, OperationFailure):
        message = (error.details or {}).get("errmsg") or str(error).split(", full error:")[0]
        return f"{type(error).__name__} {error.code}: {str(message)[:200]}"
    return type(error).__name__


# --- the retriever -----------------------------------------------------------------------------


class CatalogGuard:
    """A `Retriever` over `inner` that serves only the `live` catalogs. A search or a facet count
    that names another catalog raises `RetrievalUnavailable` instead of quietly finding nothing.
    `get_products` passes through: an ID from a catalog that isn't live is simply not found."""

    def __init__(self, inner: Retriever, live: Collection[Catalog]):
        self.inner = inner
        self.live: tuple[Catalog, ...] = tuple(live)

    def search(self, request: SearchRequest) -> list[Hit]:
        self._check(request.filters)
        return self.inner.search(request)

    def facets(self, request: FacetRequest) -> list[FacetCount]:
        self._check(request.filters)
        return self.inner.facets(request)

    def get_products(self, ids: list[str]) -> list[ProductRecord]:
        return self.inner.get_products(ids)

    def _check(self, filters: SearchFilters) -> None:
        for catalog in filters.catalogs:
            if catalog not in self.live:
                if catalog == "extended-2023":
                    raise RetrievalUnavailable(EXTENDED_UNAVAILABLE)
                raise RetrievalUnavailable(f"The {catalog} catalog isn't available right now.")


# --- query embeddings --------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolScope:
    """The tool job running on this thread: its turn's meter, its deadline (`time.monotonic()`
    seconds), and the query vectors it has embedded (`ReusedQueryEmbeddings`). A worker the job
    starts runs in a copy of its context (`contextvars.copy_context`), so it shares all three."""

    meter: Meter | None
    deadline: float | None
    vectors: dict[tuple[str, str], list[float]] = dataclass_field(
        default_factory=dict, compare=False
    )


_scope: ContextVar[ToolScope | None] = ContextVar("nackshop_tool_scope", default=None)


@contextmanager
def tool_scope(meter: Meter | None, deadline: float | None) -> Iterator[None]:
    """Query embeddings made inside go on `meter`, fit before `deadline`, and are reused for the
    same text or photo."""
    token = _scope.set(ToolScope(meter, deadline))
    try:
        yield
    finally:
        _scope.reset(token)


def scope_deadline() -> float | None:
    """The running tool job's deadline (`time.monotonic()` seconds), or None outside one."""
    scope = _scope.get()
    return None if scope is None else scope.deadline


class ReusedQueryEmbeddings:
    """An `Embedder` over `inner` whose query embeddings are made once per tool scope (module
    docstring): `embed_query` by its text, and `embed_images` of one photo (the shopper's, as
    `AtlasRetriever` asks) by its bytes' SHA-256. A repeat inside the scope returns a copy of the
    vector it already has, with no call and so no ledger entry. Documents, several photos at once
    and any call outside a scope go straight to `inner`."""

    def __init__(self, inner: Embedder):
        self.inner = inner

    @property
    def model(self) -> str:
        return self.inner.model

    @property
    def dim(self) -> int:
        return self.inner.dim

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.inner.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._reused(("text", text), lambda: self.inner.embed_query(text))

    def embed_images(self, images: list[bytes]) -> list[list[float]]:
        if len(images) != 1:
            return self.inner.embed_images(images)
        key = ("image", hashlib.sha256(images[0]).hexdigest())
        return [self._reused(key, lambda: self.inner.embed_images(images)[0])]

    @staticmethod
    def _reused(key: tuple[str, str], embed: Callable[[], list[float]]) -> list[float]:
        scope = _scope.get()
        if scope is None:
            return embed()
        vector = scope.vectors.get(key)
        if vector is None:
            vector = list(embed())
            scope.vectors[key] = vector
        return list(vector)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class MeteredVoyageClient:
    """The client a query-time `VoyageEmbedder` calls (module docstring). `connect(timeout_s)`
    returns a `voyageai.Client` with no retries of its own and that per-request timeout; it is
    called once per attempt, so each attempt fits what is left of the tool's budget."""

    def __init__(
        self,
        connect: Callable[[float], Any],
        ledger: Ledger,
        *,
        timeout_s: float,
        retries: int,
        who: str = "retrieval",
        purpose: str = "query_embedding",
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = _utc_now,
    ):
        self._connect = connect
        self._ledger = ledger
        self._timeout_s = timeout_s
        self._retries = retries
        self._who = who
        self._purpose = purpose
        self._sleep = sleep
        self._clock = clock

    def multimodal_embed(self, **kwargs: Any) -> Any:
        scope = _scope.get()
        for attempt in range(self._retries + 1):
            timeout = self._timeout_s
            if scope is not None and scope.deadline is not None:
                left = scope.deadline - _monotonic()
                if left < MIN_ATTEMPT_S:
                    raise VoyageUnavailable(VOYAGE_UNAVAILABLE)
                timeout = min(timeout, left)
            try:
                result = self._connect(timeout).multimodal_embed(**kwargs)
                break
            except Exception as error:  # noqa: BLE001 - voyageai raises its own error classes
                if type(error).__name__ in SERVER_ERRORS:
                    raise VoyageUnavailable(VOYAGE_UNAVAILABLE) from error
                if type(error).__name__ not in RETRYABLE_ERRORS:
                    raise
                log.warning(
                    "voyage: query embedding attempt %d failed (%s)",
                    attempt + 1,
                    type(error).__name__,
                )
                if attempt == self._retries:
                    raise VoyageUnavailable(VOYAGE_UNAVAILABLE) from error
                self._sleep(RETRY_BACKOFF_S)
        self._record(str(kwargs.get("model")), result, scope)
        return result

    def _record(self, model: str, result: Any, scope: ToolScope | None) -> None:
        entry = LedgerEntry(
            time=self._clock(),
            who=self._who,
            purpose=self._purpose,
            provider="voyage",
            model=model,
            request_id=None,
            input_tokens=int(getattr(result, "text_tokens", 0) or 0),
            pixels=int(getattr(result, "image_pixels", 0) or 0),
            cost_usd=0.0,
            cost_source="free",
            trace_id=None if scope is None or scope.meter is None else scope.meter.trace_id,
        )
        if scope is not None and scope.meter is not None:
            scope.meter.entries.append(entry)
        try:
            self._ledger.record(entry)
        except Exception as error:
            log.warning("ledger: could not record a %s call: %s", model, error)
