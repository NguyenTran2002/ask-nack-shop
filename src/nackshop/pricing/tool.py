"""The store's `price_stats` tool (Prices & Partners seat; ARCHITECTURE.md 7.5).

It must finish inside one tool call's budget (F33: 15 s). The budget is what is left of the model
client's deadline when the client carries one (the agent scopes a client to the tool timeout),
else DEFAULT_BUDGET_S from the start of the call. Retrieval runs first; the one judge call gets
what is left, less a margin, as its timeout, so a slow judge ends as COULD_NOT_COMPARE before the
tool runner gives up on the whole call.
"""

import logging
import time

from nackshop.contracts.llm import ChatClient
from nackshop.contracts.pricing import (
    MIN_COMPARABLES,
    Listing,
    PriceStats,
    PriceStatsRequest,
)
from nackshop.contracts.products import LISTED_YEAR, ProductRecord
from nackshop.contracts.retrieval import Retriever, SearchFilters, SearchRequest
from nackshop.pricing.judge import run_judge
from nackshop.pricing.stats import compute_price_stats

log = logging.getLogger(__name__)

_monotonic = time.monotonic  # module-level so tests can freeze it

# Judged listings per call, the target included: about 20 short judgments fit the budget with
# reasoning off (the review measured ~190 tok/s at best). Search asks for a few more, since
# listings without one explicit price drop out.
STORE_JUDGE_CANDIDATES = 20
SEARCH_K = 30  # at most MAX_JUDGE_CANDIDATES
DEFAULT_BUDGET_S = 15.0  # F33's tool timeout, for a client that carries no deadline
RETURN_MARGIN_S = 1.0  # return this long before the budget ends
MIN_JUDGE_S = 3.0  # less than this left for the judge: don't start a call that can't finish
# Store listings never state a condition and are presumed new (the lead's D2 call, F38).
STORE_CONDITION_HINT = "presumed new (store listing; store listings state no condition)"
COULD_NOT_COMPARE = (
    "Couldn't compare prices right now: the comparison check didn't finish in time or failed. "
    "This is not a verdict on the price; try again later."
)


def _refused(reason: str, year: int | None = None) -> PriceStats:
    return PriceStats(
        basis="new",
        listed_year=year,
        count=0,
        lowest=None,
        median=None,
        highest=None,
        kept_ids=[],
        refused=reason,
    )


def _index_records(
    records: list[ProductRecord], requested: set[str]
) -> tuple[dict[str, ProductRecord], bool]:
    """Exact duplicates count once; contradictory versions must not win by return order."""
    by_id = {}
    for record in records:
        if record.id not in requested:
            continue
        previous = by_id.get(record.id)
        if previous is not None and previous != record:
            return {}, True
        by_id[record.id] = record
    return by_id, False


def _listing(record: ProductRecord) -> Listing | None:
    price = record.price
    # Listing has one scalar price and PriceStats has no field for a range convention.
    # Do not silently treat a range's minimum or midpoint as an observed single offer.
    if price is None or price.low != price.high:
        return None
    return Listing(
        listing_id=record.id,
        title=record.title,
        price=price.low,
        source=record.catalog,
        listed_year=price.listed_year,
        # ProductRecord has no condition field: store listings are presumed new, and the judge
        # still reads a title that says used, refurbished, renewed or open-box.
        condition_hint=STORE_CONDITION_HINT,
        url=None,
    )


def _budget_s(llm: ChatClient) -> float:
    """What is left of the client's deadline (a metered client scoped by the agent), else the
    default budget."""
    remaining = getattr(llm, "remaining_s", None)
    left = remaining() if callable(remaining) else None
    return DEFAULT_BUDGET_S if left is None else left


def price_stats(
    req: PriceStatsRequest, retriever: Retriever, llm: ChatClient, *, model: str
) -> PriceStats:
    """The target from `retriever.get_products`, similar products from `retriever.search`,
    labelled by the comparables judge (`run_judge`, the only model call), then
    `compute_price_stats` over the ones labelled `same_new`.

    One search in the target's catalog, at most STORE_JUDGE_CANDIDATES distinct candidates
    including the target, one judge call, and no other model calls. Full records supply prices,
    never search-hit snippets or context. Missing/range prices cannot be reduced to a scalar
    without inventing a convention, so they are excluded (or refused for the target). Store
    listings reach the judge presumed new (STORE_CONDITION_HINT); colour and size variants count
    as the same product (the judge's prompt). This entry point keeps same_new as the original
    contract requires.

    The call fits its budget (module docstring): a judge call that fails, times out or can't
    start in time refuses with COULD_NOT_COMPARE, never "not enough comparables". Retrieval
    failures propagate to the existing runtime error handler, never become an empty successful
    comparison. Acceptance test: tests/acceptance/pricing/test_stats.py.
    """
    deadline = _monotonic() + _budget_s(llm)
    targets, conflict = _index_records(retriever.get_products([req.product_id]), {req.product_id})
    if conflict:
        return _refused("Conflicting target records share the requested product ID.")
    target_record = targets.get(req.product_id)
    if target_record is None:
        return _refused("The requested product was not found in the store catalogs.")
    year = LISTED_YEAR[target_record.catalog]
    target = _listing(target_record)
    if target is None:
        return _refused(
            "The target needs one explicit listed price, not a missing price or range.", year
        )

    hits = retriever.search(
        SearchRequest(
            text=target_record.title,
            filters=SearchFilters(catalogs=[target_record.catalog]),
            sort="relevance",
            k=SEARCH_K,
        )
    )
    # Reserve a place for the observed target. No price/condition shortcut labels it same_new.
    ids = [target.listing_id]
    for hit in hits[:SEARCH_K]:
        if hit.catalog == target_record.catalog and hit.product_id not in ids:
            ids.append(hit.product_id)
        if len(ids) == SEARCH_K:
            break
    others = ids[1:]
    records, conflict = _index_records(
        retriever.get_products(others) if others else [], set(others)
    )
    if conflict:
        return _refused(
            "Conflicting candidate records share a product ID; no prices were pooled.", year
        )
    candidates = [target]
    for key in others:
        record = records.get(key)
        # Recheck the actual record, even if a retriever's hit claims the preferred catalog.
        if record is not None and record.catalog == target_record.catalog:
            listing = _listing(record)
            if listing is not None:
                candidates.append(listing)
        if len(candidates) == STORE_JUDGE_CANDIDATES:
            break
    if len(candidates) < MIN_COMPARABLES:
        return _refused(
            f"Only {len(candidates)} distinct single-price listings were available in {year}; "
            f"at least {MIN_COMPARABLES} are needed before judging comparability.",
            year,
        )
    left = deadline - _monotonic() - RETURN_MARGIN_S
    if left < MIN_JUDGE_S:
        log.warning("price_stats: %.1f s left for the judge; no comparison started", left)
        return _refused(COULD_NOT_COMPARE, year)
    run = run_judge(target, candidates, req.context, llm, model=model, timeout_s=left)
    if run.failure is not None:
        return _refused(COULD_NOT_COMPARE, year)
    return compute_price_stats(candidates, run.judgments, "new")
