"""What a chat turn runs on: the retriever, the chat client, the ledger, the state signer, the color
table that fills product cards, the product photos the model sees (`PRODUCT_PHOTOS`), and the other
seats' entry points while they are optional (`None` while a seat's code is a stub).

The retriever (F44, `_build_retriever`): `RETRIEVER=fixture` forces the fixture catalogs. Otherwise
the Retrieval seat's `AtlasRetriever` is used once its code is real and `VOYAGE_API_KEY` and
`MONGO_URI_PROJECT` are set (`RETRIEVER=atlas` refuses to start without them; `auto`, the default,
falls back to the fixture catalogs with a warning, except on Cloud Run, where `K_SERVICE` is set and
`auto` means `atlas`, so a deploy missing a secret never serves the fixture catalogs). Once Atlas is
chosen it never falls back: a
project catalog that can't serve stops the process with `RetrieverStartupError`, and an extended
range that can't serve (not built, `MONGO_URI_EXTENDED` unset, built at another dimension) is left
out with a warning, so its searches fail with a clear tool error."""

import logging
import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import openai
from pydantic import SecretStr
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from nackshop.agent.atlas import (
    CatalogGuard,
    CatalogStatus,
    MeteredVoyageClient,
    RetrieverStartupError,
    ReusedQueryEmbeddings,
    mongo_error_text,
    probe_catalog,
)
from nackshop.agent.cards import ColorTable
from nackshop.agent.photos import ProductPhotos
from nackshop.agent.state import StateSigner
from nackshop.config import DB_EXTENDED, DB_LIVE, DB_PROJECT, Settings
from nackshop.contracts.ledger import Ledger
from nackshop.contracts.llm import ChatClient
from nackshop.contracts.partners import PartnerCatalog, PartnerReport
from nackshop.contracts.pricing import PriceStats
from nackshop.contracts.products import Catalog
from nackshop.contracts.retrieval import Retriever
from nackshop.contracts.stub import is_stub
from nackshop.ledger.metered import Meter, MeteredChatClient, openrouter_routing
from nackshop.ledger.store import InMemoryLedger, MongoLedger
from nackshop.partners.client import ShopifyCatalogClient
from nackshop.partners.subagent import run_partner_search
from nackshop.pricing.tool import price_stats
from nackshop.retrieval.embedder import VoyageEmbedder
from nackshop.retrieval.search import AtlasRetriever, Floors

# F44: the floors the live retriever uses (search.VOYAGE_512_FLOORS holds the measured relevance
# floors, off until re-measured for the current document fields).
SEARCH_FLOORS = Floors(sorted_within=0.05)

if TYPE_CHECKING:  # `intake` imports `prompts`, which imports this module: the cycle is broken here
    from nackshop.agent.intake import FirstReader

log = logging.getLogger(__name__)

# Every `MongoClient` on cluster A (the ledger, the traces): tz-aware datetimes (MongoLedger's
# gotcha), and fail fast, so an unreachable Atlas can't stall a model call (metering records each
# one) or the end of a stream (its trace and budget re-read). timeoutMS bounds every operation,
# server selection included.
MONGO_OPTIONS: dict[str, Any] = {
    "tz_aware": True,
    "serverSelectionTimeoutMS": 3000,
    "timeoutMS": 5000,
}

CATALOGS: tuple[Catalog, ...] = ("project-2020", "extended-2023")

# The signature of `nackshop.pricing.tool.price_stats(req, retriever, llm, *, model)`.
PriceStatsFn = Callable[..., PriceStats]
# The signature of `nackshop.partners.subagent.run_partner_search(history, question, image, llm,
# catalog, limits, *, model, judge=None)`.
PartnerSearchFn = Callable[..., PartnerReport]


@dataclass
class Services:
    retriever: Retriever
    chat: ChatClient
    ledger: Ledger
    signer: StateSigner
    price_stats: PriceStatsFn | None = None
    partner_search: PartnerSearchFn | None = None
    partner_catalog: PartnerCatalog | None = None
    retriever_kind: str = "custom"
    colors: ColorTable | None = None  # the colors of `get_products` cards; None: no colors
    live_catalogs: tuple[Catalog, ...] = CATALOGS  # the catalogs `retriever` can search
    # The product photos the model sees after a tool step (`nackshop.agent.photos`); None: none
    product_photos: ProductPhotos | None = None
    # The first read of a typed turn (`nackshop.agent.intake`); None: off, the turn runs as before
    first_reader: "FirstReader | None" = None

    @property
    def partners_wired(self) -> bool:
        """Whether partner search can run: the subagent and the partner catalog are both here."""
        return self.partner_search is not None and self.partner_catalog is not None

    def turn_client(self, settings: Settings, trace_id: str) -> MeteredChatClient:
        """The metered client of one chat turn: the agent's answer calls on OpenRouter with
        zero-data-retention routing, on a fresh meter. Tools scope siblings from it."""
        return MeteredChatClient(
            self.chat,
            self.ledger,
            Meter(trace_id),
            who="agent",
            purpose="answer",
            provider="openrouter",
            routing=openrouter_routing(settings),
            list_prices={
                settings.agent_model: (
                    settings.agent_price_in_per_mtok,
                    settings.agent_price_out_per_mtok,
                )
            },
        )


class NoKeyChatClient:
    """A `ChatClient` for a process with no OpenRouter key: services still build (the retriever
    and the tools work), and the first model call says what is missing."""

    def __init__(self) -> None:
        self.chat = self
        self.completions = self

    def create(self, **kwargs: Any) -> Any:
        raise RuntimeError("OPENROUTER_API_KEY is not set")


def build_services(settings: Settings, *, ledger: Ledger | None = None) -> Services:
    """The services of a running process. **The one place other seats' real code plugs in**: each
    optional piece is used only once its owner removed the `@stub` marker, and a missing piece
    falls back with a warning, so `retriever_kind`, `live_catalogs` and the `None`s say what is
    wired. Raises `RetrieverStartupError` when real store search is asked for but can't serve
    (module docstring).

    `ledger`: where every metered call records its spend (each turn's chat client, the Voyage
    query client), in place of `adsp32027_live`; no Mongo connection is opened for it (an eval run
    that must not touch the live ledger). Cluster A is still opened for the project catalog when
    Atlas answers. None: `MongoLedger` on cluster A, or in memory without `MONGO_URI_PROJECT`."""
    from nackshop.agent.intake import FirstReader  # a module-level import is a cycle

    key = settings.openrouter_api_key
    if key is None:
        log.warning("OPENROUTER_API_KEY is not set: model calls will fail")
        chat: ChatClient = NoKeyChatClient()
    else:
        chat = openai.OpenAI(
            base_url=settings.openrouter_base_url,
            api_key=key.get_secret_value(),
            timeout=settings.model_timeout_s,
            # OpenRouter's provider fallbacks cover provider errors; an SDK retry would only
            # repeat a slow call past the turn's deadline (the loop sets each call's timeout).
            max_retries=0,
        )

    cluster_a: MongoClient | None = None  # the ledger, the traces and the project catalog
    if ledger is not None:
        pass  # given: no connection for it (the retriever opens cluster A if it needs it)
    elif settings.mongo_uri_project is None:
        log.warning("MONGO_URI_PROJECT is not set: the ledger is in memory and lost on exit")
        ledger = InMemoryLedger()
    else:
        cluster_a = MongoClient(settings.mongo_uri_project.get_secret_value(), **MONGO_OPTIONS)
        ledger = MongoLedger(cluster_a[DB_LIVE])

    if settings.state_secret is None:
        log.warning("STATE_SECRET is not set: a random key signs state tokens until this exits")
        secret = secrets.token_bytes(32)
    else:
        secret = settings.state_secret.get_secret_value().encode()

    partner_catalog = None
    if not is_stub(ShopifyCatalogClient) and settings.partner_profile_url:
        try:
            partner_catalog = ShopifyCatalogClient(settings.partner_profile_url)
        except ValueError as error:  # the reason, never the configured value
            log.warning("PARTNER_PROFILE_URL is not usable (%s): partner search stays off", error)

    retriever, retriever_kind, live_catalogs = _build_retriever(settings, ledger, cluster_a)
    return Services(
        retriever=retriever,
        chat=chat,
        ledger=ledger,
        signer=StateSigner(secret),
        price_stats=None if is_stub(price_stats) else price_stats,
        partner_search=None if is_stub(run_partner_search) else run_partner_search,
        partner_catalog=partner_catalog,
        retriever_kind=retriever_kind,
        colors=_build_colors(settings),
        live_catalogs=live_catalogs,
        product_photos=ProductPhotos.from_settings(settings) if settings.product_photos else None,
        first_reader=FirstReader() if settings.intake_guard else None,
    )


def _build_colors(settings: Settings) -> ColorTable | None:
    """The color table over `settings.color_tables`, read on first use; None, with a warning,
    when none of those files exists (relative paths are read from the working directory, so a
    deployed image must carry `manifests/`)."""
    if any(path.exists() for path in settings.color_tables):
        return ColorTable.from_files(settings.color_tables)
    log.warning(
        "no color table found (%s): product cards from get_products carry no colors",
        ", ".join(str(path) for path in settings.color_tables),
    )
    return None


def _build_retriever(
    settings: Settings, ledger: Ledger, cluster_a: MongoClient | None
) -> tuple[Retriever, str, tuple[Catalog, ...]]:
    """The retriever, its kind (`atlas` or `fixture`) and the catalogs it can search (module
    docstring). `cluster_a` is the ledger's client: None without `MONGO_URI_PROJECT`, or when the
    ledger was given (Atlas then opens cluster A for the catalog alone)."""
    if settings.retriever == "fixture":
        log.warning("RETRIEVER=fixture: answering from the fixture catalogs")
        return _fixture_retriever()
    mode = settings.retriever
    if mode == "auto" and os.environ.get("K_SERVICE"):
        log.warning("RETRIEVER=auto on Cloud Run (K_SERVICE is set): Atlas is required")
        mode = "atlas"
    missing = _atlas_missing(settings)
    uri, key = settings.mongo_uri_project, settings.voyage_api_key
    if missing is None and uri is not None and key is not None:  # nothing missing: both are set
        if cluster_a is None:
            cluster_a = MongoClient(uri.get_secret_value(), **MONGO_OPTIONS)
        return _atlas_retriever(settings, ledger, cluster_a, key)
    if mode == "atlas":
        why = "RETRIEVER=atlas" if settings.retriever == "atlas" else "RETRIEVER=auto on Cloud Run"
        raise RetrieverStartupError(
            f"{why} needs Atlas, but {missing}. Set it up, or set RETRIEVER=fixture to answer "
            "from the fixture catalogs."
        )
    log.warning("no real retriever (%s): answering from the fixture catalogs", missing)
    return _fixture_retriever()


def _fixture_retriever() -> tuple[Retriever, str, tuple[Catalog, ...]]:
    from nackshop.testing.services import fixture_retriever  # a module-level import is a cycle

    return fixture_retriever(), "fixture", CATALOGS


def _atlas_missing(settings: Settings) -> str | None:
    """What real store search still lacks, by name (never a value); None when nothing."""
    missing = []
    if is_stub(AtlasRetriever):
        missing.append("the Retrieval seat's AtlasRetriever is still a stub")
    if settings.voyage_api_key is None:
        missing.append("VOYAGE_API_KEY is not set")
    if settings.mongo_uri_project is None:
        missing.append("MONGO_URI_PROJECT is not set")
    return "; ".join(missing) or None


def _atlas_retriever(
    settings: Settings, ledger: Ledger, cluster_a: MongoClient, voyage_key: SecretStr
) -> tuple[Retriever, str, tuple[Catalog, ...]]:
    """`AtlasRetriever` over the catalogs that can serve, behind a `CatalogGuard`, querying with a
    metered `VoyageEmbedder` at the project index's dimension, its query vectors reused within a
    tool job. Raises `RetrieverStartupError` when the project catalog can't serve."""
    project = probe_catalog(cluster_a[DB_PROJECT], "project-2020")
    if not project.live:
        raise RetrieverStartupError(
            f"Store search is configured (RETRIEVER={settings.retriever}), but the project "
            f"catalog can't serve: {project.reason}. Build the 2020 index on cluster A, or set "
            "RETRIEVER=fixture to answer from the fixture catalogs."
        )
    extended, extended_db = _probe_extended(settings, project)
    dbs = {"project-2020": cluster_a[DB_PROJECT]}
    if extended_db is not None:
        dbs["extended-2023"] = extended_db
    else:
        log.warning(
            "the extended range is unavailable (%s): its searches fail with a tool error until "
            "it is built and the API restarts",
            extended.reason,
        )
    live = tuple(dbs)
    # One embedding per query text or photo within a tool job: an empty search widened without a
    # filter searches again with the same vectors (`ReusedQueryEmbeddings`).
    embedder = ReusedQueryEmbeddings(
        VoyageEmbedder(
            dim=project.dim,
            client=MeteredVoyageClient(
                _voyage_connector(voyage_key),
                ledger,
                timeout_s=settings.voyage_query_timeout_s,
                retries=settings.voyage_query_retries,
            ),
        )
    )
    # WARNING, one line per process: uvicorn's default logging hides INFO from nackshop loggers.
    log.warning("retriever: atlas; %s; %s", project.describe(), extended.describe())
    # Only the sorted-search limit is on (F44): the 0.72 relevance floors were measured on long
    # model-written queries over the old document fields, so they could empty a short brand or
    # model-number search. Re-measure them on the built index before turning them on.
    return CatalogGuard(AtlasRetriever(dbs, embedder, floors=SEARCH_FLOORS), live), "atlas", live


def _probe_extended(settings: Settings, project: CatalogStatus) -> tuple[CatalogStatus, Any]:
    """The extended range's status on cluster B, and its database when it can serve: its index
    must be built at the project index's dimension (`AtlasRetriever` embeds one query for both
    catalogs)."""
    if settings.mongo_uri_extended is None:
        reason = "MONGO_URI_EXTENDED is not set"
        return CatalogStatus(catalog="extended-2023", live=False, reason=reason), None
    try:
        cluster_b = MongoClient(settings.mongo_uri_extended.get_secret_value(), **MONGO_OPTIONS)
    # A malformed URI or a failed SRV lookup (PyMongoError), or a bad port (a plain ValueError)
    except (PyMongoError, ValueError) as error:
        reason = f"MONGO_URI_EXTENDED is not usable ({mongo_error_text(error)})"
        return CatalogStatus(catalog="extended-2023", live=False, reason=reason), None
    status = probe_catalog(cluster_b[DB_EXTENDED], "extended-2023")
    if status.live and status.dim != project.dim:
        status = replace(
            status,
            live=False,
            reason=(
                f"its index is built for {status.dim} dimensions and the project catalog's for "
                f"{project.dim}, but one query embedding serves both catalogs"
            ),
        )
    if not status.live:
        cluster_b.close()
        return status, None
    return status, cluster_b[DB_EXTENDED]


def _voyage_connector(key: SecretStr) -> Callable[[float], Any]:
    """`connect(timeout_s)` for `MeteredVoyageClient`: a `voyageai.Client` with no retries of its
    own. A closure, so no repr ever shows the key."""

    def connect(timeout_s: float) -> Any:
        import voyageai

        return voyageai.Client(api_key=key.get_secret_value(), max_retries=0, timeout=timeout_s)

    return connect
