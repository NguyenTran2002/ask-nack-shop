"""What a chat turn runs on: the retriever, the chat client, the ledger, the state signer, and the
other seats' entry points while they are optional (`None` while a seat's code is a stub)."""

from collections.abc import Callable
from dataclasses import dataclass

from nackshop.agent.state import StateSigner
from nackshop.config import Settings
from nackshop.contracts.ledger import Ledger
from nackshop.contracts.llm import ChatClient
from nackshop.contracts.partners import PartnerCatalog, PartnerReport
from nackshop.contracts.pricing import PriceStats
from nackshop.contracts.retrieval import Retriever
from nackshop.ledger.metered import Meter, MeteredChatClient, openrouter_routing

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
