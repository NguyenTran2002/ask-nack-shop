"""What a chat turn runs on: the retriever, the chat client, the ledger, the state signer, the color
table that fills product cards, and the other seats' entry points while they are optional (`None`
while a seat's code is a stub)."""

import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import openai
from pymongo import MongoClient

from nackshop.agent.cards import ColorTable
from nackshop.agent.state import StateSigner
from nackshop.config import DB_LIVE, Settings
from nackshop.contracts.ledger import Ledger
from nackshop.contracts.llm import ChatClient
from nackshop.contracts.partners import PartnerCatalog, PartnerReport
from nackshop.contracts.pricing import PriceStats
from nackshop.contracts.retrieval import Retriever
from nackshop.contracts.stub import is_stub
from nackshop.ledger.metered import Meter, MeteredChatClient, openrouter_routing
from nackshop.ledger.store import InMemoryLedger, MongoLedger
from nackshop.partners.client import ShopifyCatalogClient
from nackshop.partners.subagent import run_partner_search
from nackshop.pricing.tool import price_stats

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


def build_services(settings: Settings) -> Services:
    """The services of a running process. **The one place other seats' real code plugs in**: each
    optional piece is used only once its owner removed the `@stub` marker, and a missing piece
    falls back with a warning, so `retriever_kind` and the `None`s say what is wired."""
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

    if settings.mongo_uri_project is None:
        log.warning("MONGO_URI_PROJECT is not set: the ledger is in memory and lost on exit")
        ledger: Ledger = InMemoryLedger()
    else:
        client = MongoClient(settings.mongo_uri_project.get_secret_value(), **MONGO_OPTIONS)
        ledger = MongoLedger(client[DB_LIVE])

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

    retriever, retriever_kind = _build_retriever(settings)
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


def _build_retriever(settings: Settings) -> tuple[Retriever, str]:
    """The retriever and its kind. For now the fixture catalogs; the integration task replaces
    this with `AtlasRetriever(dbs, <Voyage embedder>)` once the Retrieval seat lands."""
    from nackshop.testing.services import fixture_retriever  # a module-level import is a cycle

    log.warning("no real retriever yet: answering from the fixture catalogs")
    return fixture_retriever(), "fixture"
