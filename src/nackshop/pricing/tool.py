"""The store's `price_stats` tool (Prices & Partners seat; ARCHITECTURE.md 7.5)."""

from nackshop.contracts.llm import ChatClient
from nackshop.contracts.pricing import PriceStats, PriceStatsRequest
from nackshop.contracts.retrieval import Retriever
from nackshop.contracts.stub import stub


@stub
def price_stats(
    req: PriceStatsRequest, retriever: Retriever, llm: ChatClient, *, model: str
) -> PriceStats:
    """The target from `retriever.get_products`, similar products from `retriever.search`,
    labelled by `judge_comparables` (the only model calls), then `compute_price_stats` over the
    ones labelled `same_new`.

    Acceptance test: tests/acceptance/pricing/test_stats.py.
    """
    raise NotImplementedError
