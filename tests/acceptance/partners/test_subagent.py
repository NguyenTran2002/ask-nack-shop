"""Acceptance: the partner merchants subagent, `run_partner_search`.

It runs on a `ScriptedLLM` and a `FakePartnerCatalog` over the eight synthetic partner products.
The scripted model speaks the subagent's protocol: it calls a `search_catalog` tool (argument
`query`) and ends with a reply without tool calls whose content is
`{"query_understood": ..., "text": ..., "partner_ids": [...]}`. Records in the report come only
from the catalog's results, never from the model's text; a run that hits a limit still returns a
report. Every run gets a deterministic `FakeJudge` as `judge`, so the scripted replies cover only
the search loop, and the subagent may judge offers as often as it likes (zero times included).
`ShopifyCatalogClient` has no acceptance test until real responses are recorded. Skips with
`STUB:` while `run_partner_search` is a stub.
"""

import json
from typing import Any

from nackshop.contracts.partners import PartnerLimits, PartnerProduct, PartnerReport
from nackshop.contracts.pricing import MAX_JUDGE_CANDIDATES, JudgedListing, Listing
from nackshop.partners.subagent import run_partner_search
from nackshop.testing import FakePartnerCatalog, ScriptedLLM, ScriptedReply
from nackshop.testing import fixture_partner_products as partner_products
from nackshop.testing.acceptance import skip_if_stub

MODEL = "test/partner-model"
QUESTION = "Can partners sell me the Triple Eight Sweatsaver helmet in black, size small?"
HISTORY = [
    {"role": "user", "content": "Do you have a skateboard helmet for a teenager?"},
    {"role": "assistant", "content": "We carry the Triple Eight Sweatsaver Liner helmet."},
]
QUERY = "Triple Eight Sweatsaver"  # matches fx-p1 and fx-p2 only
# A model that never stops searching: a new query each time, each matching some product.
ENDLESS = (
    "helmet sweatsaver triple eight liner skateboarding rubber small kids multi-sport rear light "
    "blue sticker pack vinyl wooden rainbow stacker pieces solar system jigsaw puzzle adjustable "
    "inline skates green plush moth"
).split()


class FakeJudge:
    """Stands in for `judge_comparables`: listings of the Sweatsaver helmet are the same product
    (used when the listing says used or refurbished), the rest `not_comparable`. Like the real
    judge, it takes at most MAX_JUDGE_CANDIDATES candidates. Records every call."""

    def __init__(self):
        self.calls: list[tuple[Listing, list[Listing], str | None]] = []

    def __call__(
        self, target: Listing, candidates: list[Listing], context: str | None
    ) -> list[JudgedListing]:
        if len(candidates) > MAX_JUDGE_CANDIDATES:
            raise ValueError(f"{len(candidates)} candidates, above {MAX_JUDGE_CANDIDATES}")
        self.calls.append((target, list(candidates), context))
        return [
            JudgedListing(listing_id=c.listing_id, label=_label(c), reason="fake judge")
            for c in candidates
        ]


def _label(listing: Listing) -> str:
    if "sweatsaver" not in listing.title.lower():
        return "not_comparable"
    used = any(word in (listing.condition_hint or "").lower() for word in ("used", "refurb"))
    return "same_used" if used else "same_new"


def _run(llm: ScriptedLLM, catalog: FakePartnerCatalog, limits: PartnerLimits) -> PartnerReport:
    """One run on the conversation and question above, no shopper photo, a fresh FakeJudge."""
    return run_partner_search(
        HISTORY, QUESTION, None, llm, catalog, limits, model=MODEL, judge=FakeJudge()
    )


def _search(query: str) -> ScriptedReply:
    return ScriptedReply(tool_calls=[("search_catalog", {"query": query})])


def _final(partner_ids: list[str]) -> ScriptedReply:
    report = {
        "query_understood": "The Triple Eight Sweatsaver helmet, black, size small",
        # A text the filter keeps, so no text repair (F91) follows: the scripted replies still
        # cover only the search loop.
        "text": "Partners list it new, and some also have used offers.",
        "partner_ids": partner_ids,
    }
    return ScriptedReply(content=json.dumps(report))


def _field(message: Any, name: str) -> Any:
    """A field of a request message, whether the caller sent a dict or an SDK object."""
    return message.get(name) if isinstance(message, dict) else getattr(message, name, None)


def _assert_records_from_catalog(report: PartnerReport) -> None:
    catalog_products = {product.partner_id: product for product in partner_products()}
    for record in report.records:
        assert isinstance(record, PartnerProduct)
        assert record.partner_id in catalog_products, record.partner_id
        assert record == catalog_products[record.partner_id], record.partner_id


def test_one_search_then_a_report():
    skip_if_stub(run_partner_search)
    llm = ScriptedLLM([_search(QUERY), _final(["fx-p1", "fx-p2", "fx-invented"])])
    catalog = FakePartnerCatalog(partner_products())
    limits = PartnerLimits()

    report = _run(llm, catalog, limits)

    assert isinstance(report, PartnerReport)
    assert report.query_understood.strip()
    assert report.text.strip()
    _assert_records_from_catalog(report)
    assert {record.partner_id for record in report.records} == {"fx-p1", "fx-p2"}
    assert 1 <= catalog.calls <= limits.max_catalog_calls
    assert report.catalog_calls == catalog.calls
    assert QUERY.lower() in catalog.requests[0]["query"].lower()


def test_the_model_gets_the_question_the_tool_and_its_results():
    skip_if_stub(run_partner_search)
    llm = ScriptedLLM([_search(QUERY), _final(["fx-p1"])])
    catalog = FakePartnerCatalog(partner_products())

    _run(llm, catalog, PartnerLimits())

    assert len(llm.requests) == 2
    assert all(request["model"] == MODEL for request in llm.requests)
    first = llm.requests[0]
    sent = json.dumps(first["messages"], default=str)
    assert QUESTION in sent
    assert all(message["content"] in sent for message in HISTORY)  # the conversation, too
    tool_names = [tool["function"]["name"] for tool in first.get("tools") or []]
    assert "search_catalog" in tool_names
    # The search's results go back to the model as the answer to its tool call.
    tool_messages = [m for m in llm.requests[1]["messages"] if _field(m, "role") == "tool"]
    assert [_field(m, "tool_call_id") for m in tool_messages] == ["call_0_0"]


def test_a_model_that_keeps_searching_stops_at_max_catalog_calls():
    skip_if_stub(run_partner_search)
    llm = ScriptedLLM([_search(query) for query in ENDLESS])
    catalog = FakePartnerCatalog(partner_products())
    limits = PartnerLimits(max_steps=20, max_catalog_calls=3)

    report = _run(llm, catalog, limits)

    assert isinstance(report, PartnerReport)
    assert catalog.calls == limits.max_catalog_calls
    assert report.catalog_calls == catalog.calls
    _assert_records_from_catalog(report)
    assert len(llm.requests) <= limits.max_steps + 1


def test_a_model_that_keeps_searching_stops_at_max_steps():
    skip_if_stub(run_partner_search)
    llm = ScriptedLLM([_search(query) for query in ENDLESS])
    catalog = FakePartnerCatalog(partner_products())
    limits = PartnerLimits(max_steps=3, max_catalog_calls=20)

    report = _run(llm, catalog, limits)

    assert isinstance(report, PartnerReport)
    assert len(llm.requests) <= limits.max_steps + 1  # one wrap-up call allowed
    assert catalog.calls <= limits.max_steps
    assert report.catalog_calls == catalog.calls
    _assert_records_from_catalog(report)
