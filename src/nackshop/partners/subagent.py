"""The partner merchants subagent: its loop and its report (Prices & Partners seat;
ARCHITECTURE.md 7.4)."""

from collections.abc import Callable

from nackshop.contracts.llm import ChatClient
from nackshop.contracts.partners import PartnerCatalog, PartnerLimits, PartnerReport
from nackshop.contracts.pricing import JudgedListing, Listing
from nackshop.contracts.stub import stub


@stub
def run_partner_search(
    history: list[dict],
    question: str,
    image: bytes | None,
    llm: ChatClient,
    catalog: PartnerCatalog,
    limits: PartnerLimits,
    *,
    model: str,
    judge: Callable[[Listing, list[Listing], str | None], list[JudgedListing]] | None = None,
) -> PartnerReport:
    """Search partners for `question` in a tool loop on `model`: it offers a `search_catalog`
    tool (argument `query`, plus any you add) and stops at a reply without tool calls, whose
    content is `{"query_understood", "text", "partner_ids"}`, or at a limit (still a report).
    Records come only from `catalog` results. Offers are judged, when you choose to, through
    `judge` (None: `judge_comparables` with the same `llm` and `model`).

    Acceptance test: tests/acceptance/partners/test_subagent.py.
    """
    raise NotImplementedError
