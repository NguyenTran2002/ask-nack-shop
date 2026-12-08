"""Acceptance: the comparables judge, `judge_comparables`.

One forced-JSON model call over at most MAX_JUDGE_CANDIDATES candidates. The model's reply
(`message.content`, scripted here with `ScriptedLLM`) is `{"judgments": [{"listing_id", "label",
"reason"}, ...]}`; the judge returns one `JudgedListing` per candidate and drops any ID it wasn't
given. Skips with `STUB:` while `judge_comparables` is a stub.
"""

import json

import pytest

from nackshop.contracts.pricing import MAX_JUDGE_CANDIDATES, JudgedListing, Listing
from nackshop.pricing.judge import judge_comparables
from nackshop.testing import COMPARABLE_GROUP, ScriptedLLM, ScriptedReply, fixture_records
from nackshop.testing.acceptance import skip_if_stub

MODEL = "test/judge-model"
TARGET_ID = COMPARABLE_GROUP[0]


def _listings() -> dict[str, Listing]:
    """Every priced fixture product as a listing (66: more than MAX_JUDGE_CANDIDATES)."""
    records = fixture_records("project-2020") + fixture_records("extended-2023")
    return {
        record.id: Listing(
            listing_id=record.id,
            title=record.title,
            price=record.price.low,
            source=record.catalog,
            listed_year=record.price.listed_year,
        )
        for record in records
        if record.price is not None
    }


def _reply(labels: dict[str, str]) -> ScriptedReply:
    judgments = [
        {"listing_id": listing_id, "label": label, "reason": "scripted"}
        for listing_id, label in labels.items()
    ]
    return ScriptedReply(content=json.dumps({"judgments": judgments}))


def _case() -> tuple[Listing, list[Listing], dict[str, str]]:
    """The target helmet, the other four listings of it plus three unrelated products, and the
    label the scripted model gives each candidate."""
    listings = _listings()
    others = [pid for pid in listings if pid not in COMPARABLE_GROUP][:3]
    candidates = [listings[pid] for pid in (*COMPARABLE_GROUP[1:], *others)]
    labels = {pid: "same_new" for pid in COMPARABLE_GROUP[1:]}
    labels |= dict(zip(others, ("accessory", "not_comparable", "different_model"), strict=True))
    return listings[TARGET_ID], candidates, labels


def test_one_judgment_per_candidate():
    skip_if_stub(judge_comparables)
    target, candidates, labels = _case()
    llm = ScriptedLLM([_reply(labels)])

    judged = judge_comparables(target, candidates, None, llm, model=MODEL)

    assert all(isinstance(item, JudgedListing) for item in judged)
    assert sorted(item.listing_id for item in judged) == sorted(c.listing_id for c in candidates)
    assert {item.listing_id: item.label for item in judged} == labels
    assert len(llm.requests) == 1  # one model call
    assert llm.requests[0]["model"] == MODEL


def test_it_drops_ids_it_was_not_given():
    skip_if_stub(judge_comparables)
    target, candidates, labels = _case()
    invented = {"B0NOTGIVEN": "same_new", "fx-invented": "same_new"}
    llm = ScriptedLLM([_reply(labels | invented)])

    judged = judge_comparables(target, candidates, None, llm, model=MODEL)

    assert sorted(item.listing_id for item in judged) == sorted(c.listing_id for c in candidates)


def test_the_context_reaches_the_model():
    skip_if_stub(judge_comparables)
    target, candidates, labels = _case()
    context = "The shopper needs a helmet for a child with a small head."
    llm = ScriptedLLM([_reply(labels)])

    judge_comparables(target, candidates, context, llm, model=MODEL)

    assert context in json.dumps(llm.requests[0]["messages"], default=str)


def test_it_takes_up_to_fifty_candidates():
    skip_if_stub(judge_comparables)
    listings = _listings()
    target = listings[TARGET_ID]
    candidates = [li for pid, li in listings.items() if pid != TARGET_ID][:MAX_JUDGE_CANDIDATES]
    assert len(candidates) == MAX_JUDGE_CANDIDATES == 50
    llm = ScriptedLLM([_reply(dict.fromkeys((c.listing_id for c in candidates), "comparable"))])

    judged = judge_comparables(target, candidates, None, llm, model=MODEL)

    assert len(judged) == MAX_JUDGE_CANDIDATES
    assert len(llm.requests) == 1


def test_more_than_fifty_candidates_raise_before_any_call():
    skip_if_stub(judge_comparables)
    listings = _listings()
    target = listings[TARGET_ID]
    candidates = [li for pid, li in listings.items() if pid != TARGET_ID]
    assert len(candidates) > MAX_JUDGE_CANDIDATES
    llm = ScriptedLLM([])

    with pytest.raises(ValueError):
        judge_comparables(target, candidates[: MAX_JUDGE_CANDIDATES + 1], None, llm, model=MODEL)

    assert llm.requests == []
