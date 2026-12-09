"""The store's `price_stats` tool (Prices & Partners seat; ARCHITECTURE.md 7.5)."""

from nackshop.contracts.llm import ChatClient
from nackshop.contracts.pricing import (
    MAX_JUDGE_CANDIDATES,
    MIN_COMPARABLES,
    Listing,
    PriceStats,
    PriceStatsRequest,
)
from nackshop.contracts.products import LISTED_YEAR, ProductRecord
from nackshop.contracts.retrieval import Retriever, SearchFilters, SearchRequest
from nackshop.pricing.judge import judge_comparables
from nackshop.pricing.stats import compute_price_stats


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
        # ProductRecord has no condition field. The judge may use explicit title evidence;
        # catalog membership, raw extras and the absence of "used" never imply "new".
        condition_hint=None,
        url=None,
    )


def price_stats(
    req: PriceStatsRequest, retriever: Retriever, llm: ChatClient, *, model: str
) -> PriceStats:
    """The target from `retriever.get_products`, similar products from `retriever.search`,
    labelled by `judge_comparables` (the only model calls), then `compute_price_stats` over the
    ones labelled `same_new`.

    One search in the target's catalog, at most 50 distinct candidates including the target,
    one judge call, and no other model calls. Full records supply prices, never search-hit
    snippets or context. Missing/range prices cannot be reduced to a scalar without inventing
    a convention, so they are excluded (or refused for the target). New/used classification
    remains the judge's job; this entry point keeps same_new as the original contract requires.

    Retrieval failures propagate to the existing runtime error handler, never become an empty
    successful comparison. Acceptance test: tests/acceptance/pricing/test_stats.py.
    """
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
            k=MAX_JUDGE_CANDIDATES,
        )
    )
    # Reserve a place for the observed target. No price/condition shortcut labels it same_new.
    ids = [target.listing_id]
    for hit in hits[:MAX_JUDGE_CANDIDATES]:
        if hit.catalog == target_record.catalog and hit.product_id not in ids:
            ids.append(hit.product_id)
        if len(ids) == MAX_JUDGE_CANDIDATES:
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
    if len(candidates) < MIN_COMPARABLES:
        return _refused(
            f"Only {len(candidates)} distinct single-price listings were available in {year}; "
            f"at least {MIN_COMPARABLES} are needed before judging comparability.",
            year,
        )
    judged = judge_comparables(target, candidates, req.context, llm, model=model)
    return compute_price_stats(candidates, judged, "new")
