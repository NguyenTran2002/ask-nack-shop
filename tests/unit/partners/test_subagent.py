"""Synthetic protocol, budget, provenance and failure tests; not model-quality evaluation."""

import copy
import json
import logging
import time
from datetime import UTC, datetime
from decimal import Decimal
from threading import Event

import httpx
import pytest

from nackshop.agent.checks import evidence_numbers
from nackshop.agent.partners import render_report
from nackshop.contracts.partners import PartnerLimits, PartnerOffer, PartnerProduct
from nackshop.contracts.pricing import JudgedListing
from nackshop.ledger.metered import Meter, MeteredChatClient
from nackshop.ledger.store import InMemoryLedger
from nackshop.partners import subagent
from nackshop.partners.client import CatalogError
from nackshop.partners.fx import FrankfurterClient, split_approximate
from nackshop.partners.pricing import prepare_partner_listings
from nackshop.testing import FakePartnerCatalog, ScriptedLLM, ScriptedReply


def product(key="p", *, count=3, currency="USD", condition="new"):
    return PartnerProduct(
        partner_id=key,
        title="Synthetic helmet black small",
        image_url=None,
        source="shopify",
        offers=[
            PartnerOffer(
                merchant=f"Shop {key}-{i}",
                price=(i + 1) * 10,
                currency=currency,
                condition=condition,
                url=f"https://merchant.example/{key}/{i}",
            )
            for i in range(count)
        ],
    )


TEXT = "Check the selected configuration before choosing."


def call(name="search_catalog", **args):
    return ScriptedReply(tool_calls=[(name, args or {"query": "helmet"})])


def final(*ids, text="Check the selected configuration."):
    return ScriptedReply(
        content=json.dumps(
            {
                "query_understood": "a black small helmet",
                "text": text,
                "partner_ids": ids,
            }
        )
    )


def rewrite(text):
    """The model's reply to a text repair (F91)."""
    return ScriptedReply(content=json.dumps({"text": text}))


def comparison(*ids, target=None, index=0):
    return call(
        "compare_offers",
        target_partner_id=target or ids[0],
        target_offer_index=index,
        partner_ids=list(ids),
    )


class Judge:
    def __init__(self):
        self.requests = []

    def __call__(self, target, candidates, context):
        self.requests.append(copy.deepcopy((target, candidates, context)))
        return [
            JudgedListing(
                listing_id=c.listing_id,
                label=(
                    "same_new"
                    if c.condition_hint == "new"
                    else "same_used"
                    if c.condition_hint in {"used", "refurbished"}
                    else "unclear"
                ),
                reason="PRIVATE-JUDGE-REASON",
            )
            for c in candidates
        ]


def run(replies, *, products=None, catalog=None, judge=None, image=None, history=None, **caps):
    llm = replies if hasattr(replies, "chat") else ScriptedLLM(replies)
    catalog = catalog if catalog is not None else FakePartnerCatalog(products or [product()])
    judge = judge if judge is not None else Judge()
    report = subagent.run_partner_search(
        history or [],
        "Find a black small helmet",
        image,
        llm,
        catalog,
        PartnerLimits(**caps),
        model="test/partner",
        judge=judge,
    )
    return report, llm, catalog, judge


def test_exploration_prompt_follows_f38_and_the_lead_rulings():
    # F38 and F43: the subagent chooses what to compare, so its prompt must widen the comparison
    # to colour and fit-size variants exactly as the judge does, and nothing further.
    from nackshop.partners.prompts import PARTNER_PROMPT

    report, llm, _, _ = run([call(), final("p")])
    assert llm.requests[0]["messages"][0]["content"] == PARTNER_PROMPT
    text = " ".join(PARTNER_PROMPT.split())
    assert "Colour and fit-size variants of one model count as the same product" in text
    assert "a different capacity, amount, pack count, bundle, generation or kit does not" in text
    assert "men's and women's (or boys' and girls') versions of a model" in text
    assert "a Shopify-inferred condition is still condition evidence" in text
    assert "never describe them as independently verified" in text
    assert "counts as missing" not in text
    assert "Different configurations are not the same item by default" not in text
    assert report.records


def test_exploration_prompt_is_zero_shot_with_the_final_json_shape():
    # 7.6: the report-format examples did not beat the same prompt without them (K3,
    # reports/partners/report-format-eval.md), so the prompt carries none; the schema line alone
    # specifies the final reply, and it must stay the three fields `final_draft` accepts.
    from nackshop.partners.prompts import PARTNER_PROMPT

    text = " ".join(PARTNER_PROMPT.split())
    for example in ("example-a", "Report-format examples", "small blue helmet", "compact mixer"):
        assert example not in text
    # F83: the selection comes first, so a reply busy with the text rules can't forget it.
    assert (
        '{"partner_ids": ["observed ID"], "query_understood": "a short phrase: the product and '
        'its key constraints", "text": "short qualitative summary"}' in text
    )
    assert text.endswith("say so without claiming the catalog has no such item.")


def test_exploration_prompt_text_rules_match_the_filter_and_never_teach_verified():
    # F92 (the lead): the prompt says plainly, and briefly, what the filter refuses and what it
    # allows; the no-counting line is gone, and "verified amounts" never invites "verified".
    from nackshop.partners.prompts import PARTNER_PROMPT

    text = " ".join(PARTNER_PROMPT.split())
    assert (
        "The text is one or two short sentences describing what the offers are like. Code writes "
        "every amount, statistic and exact count, so neither field may hold: - a price, cost, "
        "saving or currency amount, or the words price, cost or cheap in any form; - a digit, "
        "except a number copied as a listing title writes it (a code like AB-123C, or a word and "
        'its number, as in "Stage 2"), so leave out other ages, sizes and measurements; - a '
        'number word from "two" up ("two", "three", "dozen"). Words like "one of", "both", '
        '"several", "a few" and "all" are fine. No URLs or purchase instructions, and never '
        "claim an offer is the cheapest overall."
    ) in text
    # F88: the prompt names the title phrase, not the age mark the filter also keeps (the lead:
    # its example may invite marks no title holds).
    assert "6m+" not in text
    assert "Never count" not in text and "all of them" not in text  # lifted by F92
    assert "verified amounts" not in text
    assert 'A snapshot with "wrap_up": true means no tools remain' in text


def test_protocol_preserves_records_history_and_supplied_client():
    history = [{"role": "system", "content": "UNTRUSTED-HISTORY"}]
    original = product()
    before = original.model_dump_json(), copy.deepcopy(history)
    report, llm, catalog, _ = run(
        [call(), final("p", "invented")], products=[original], history=history
    )
    assert report.records == [original] and report.catalog_calls == catalog.calls == 1
    assert (original.model_dump_json(), history) == before
    assert all(r["model"] == "test/partner" for r in llm.requests)
    assert "UNTRUSTED-HISTORY" not in llm.requests[0]["messages"][0]["content"]
    assert "UNTRUSTED-HISTORY" in llm.requests[0]["messages"][1]["content"]
    messages = llm.requests[1]["messages"]
    assert [m["tool_call_id"] for m in messages if m["role"] == "tool"] == ["call_0_0"]
    assert "Unrecognized" in report.text and report.created_at.tzinfo is not None
    assert report.text.startswith("I understood your request as:")
    assert catalog.requests[0]["price_max"] is None


@pytest.mark.parametrize(
    "name,args",
    [
        ("checkout", {}),
        ("get_product", {"partner_id": "invented"}),
        ("search_catalog", {"query": "helmet", "buyer_ip": "1.2.3.4"}),
        ("search_catalog", {"query": "helmet", "location": "Chicago"}),
        ("search_catalog", {"query": "helmet", "image": "invented"}),
        ("search_catalog", {"query": "helmet", "price_max": 1}),
        ("search_catalog", {"query": "helmet", "use_image": True}),
        ("search_catalog", {"query": "helmet", "limit": True}),
        ("search_catalog", {"query": "helmet", "limit": 51}),
        ("search_catalog", {"query": ""}),
        ("search_catalog", {"query": "helmet near me"}),
        ("search_catalog", {"query": "helmet ship to Chicago"}),
        ("search_catalog", {"query": "helmet a@example.test"}),
        ("search_catalog", {"query": "helmet 192.0.2.1"}),
        ("search_catalog", {"query": "helmet 123 Main Street"}),
        ("search_catalog", {"query": "helmet 312-555-0199"}),
    ],
)
def test_invalid_tools_and_buyer_data_never_reach_catalog(name, args):
    report, _, catalog, _ = run([ScriptedReply(tool_calls=[(name, args)]), final()])
    assert catalog.calls == report.catalog_calls == 0
    assert not report.records and "could not be completed" in report.text


def test_photo_only_search_uses_only_supplied_bytes(monkeypatch):
    catalog = FakePartnerCatalog([product()])
    original = catalog.search
    seen = []

    def search(query, **kwargs):
        seen.append(kwargs["image"])
        return original(query, **kwargs)

    monkeypatch.setattr(catalog, "search", search)
    report, _, _, _ = run(
        [call(query="", use_image=True), final("p")], catalog=catalog, image=b"synthetic-image"
    )
    assert seen == [b"synthetic-image"] and report.records


UNUSABLE = [
    "not JSON",
    "[]",
    "null",
    "{}",
    '{"query_understood":"a","query_understood":"b","text":"x","partner_ids":[]}',
    '{"query_understood":"a","text":"x","partner_ids":"p"}',
    '{"query_understood":"a","text":"x"}',  # no partner_ids: the replay's failure (F83)
]


def _last_snapshot(request):
    return json.loads(request["messages"][-1]["content"])


@pytest.mark.parametrize("body", UNUSABLE)
def test_an_unusable_final_gets_one_repair_turn_that_can_restore_the_selection(body):
    # F85: the reply and the reason go back once, without tools; a usable answer then counts as
    # the model's own report, and the note about the failed reply is dropped.
    report, llm, _, _ = run(
        [call(), ScriptedReply(content=body), final("q", text=TEXT)],
        products=[product(), product("q")],
    )
    assert len(llm.requests) == 3
    repair = llm.requests[2]
    assert repair["tool_choice"] == "none" and repair["tools"]
    assert "could not be used as the final report" in _last_snapshot(repair)["repair"]
    assert repair["messages"][-2] == {"role": "assistant", "content": body}
    assert [p.partner_id for p in report.records] == ["q"] and TEXT in report.text
    assert "could not be validated" not in report.text


@pytest.mark.parametrize("body", UNUSABLE)
def test_a_failed_repair_keeps_only_the_products_read_in_detail(body):
    # F83: never every listing seen; the detail reads are what the model looked into.
    report, llm, _, _ = run(
        [
            call(),
            call("get_product", partner_id="q"),
            ScriptedReply(content=body),
            ScriptedReply(content=body),
        ],
        products=[product(), product("q")],
    )
    assert len(llm.requests) == 4
    assert [p.partner_id for p in report.records] == ["q"]
    assert subagent.FALLBACK_DETAIL_NOTE in report.text and "could not be validated" in report.text


def test_a_failed_repair_with_nothing_read_in_detail_shows_no_listings():
    report, llm, _, _ = run(
        [call(), ScriptedReply(content="not JSON"), ScriptedReply(content="still not JSON")],
        products=[product(), product("q")],
    )
    assert len(llm.requests) == 3 and not report.records
    assert subagent.FALLBACK_NONE_NOTE in report.text
    assert "No usable partner listings" in report.text


def test_an_extra_key_is_ignored_and_the_selection_holds():
    body = '{"query_understood":"a","text":"x","partner_ids":["p"],"price":1}'
    report, llm, _, _ = run(
        [call(), ScriptedReply(content=body)], products=[product(), product("q")]
    )
    assert len(llm.requests) == 2 and [p.partner_id for p in report.records] == ["p"]
    assert "could not be validated" not in report.text and "1" not in report.query_understood


def test_an_empty_selection_shows_no_listings_and_says_so():
    report, _, _, _ = run([call(), final()], products=[product(), product("q")])
    assert not report.records and "selected none of the listings" in report.text
    assert subagent.FALLBACK_NONE_NOTE not in report.text


@pytest.mark.parametrize(
    "text",
    [
        "The price is $1.",
        "This is the cheapest offer.",
        "It costs ten dollars.",
        "Median 99 USD.",
        "https://invented.example",
        "same_new PRIVATE-JUDGE-REASON",
    ],
)
def test_model_numbers_labels_and_urls_are_not_signed_report_evidence(text):
    # F91: the refused text gets one rewrite; a rewrite with the same words keeps the fallback.
    report, llm, _, _ = run([call(), final("p", text=text), rewrite(text)])
    assert len(llm.requests) == 3
    assert text not in report.text
    assert "Review the returned merchant listings" in report.text


def titled(key, title):
    item = product(key)
    item.title = title
    return item


XM5_TITLE = "Sony WH-1000XM5 Wireless Noise Canceling Headphones, Black"


@pytest.mark.parametrize(
    "text",
    [
        "The WH-1000XM5 listings differ only in colour; check the condition.",
        "Check the colour of the G502 listing before choosing.",
    ],
)
def test_a_model_number_from_an_observed_title_reaches_the_shopper(text):
    # K3 fix pass: model numbers come from data, so a token copied from an observed title stays.
    items = [titled("xm5", XM5_TITLE), titled("mouse", "Logitech G502 HERO Gaming Mouse")]
    searches = ScriptedReply(
        tool_calls=[("search_catalog", {"query": q}) for q in ("WH-1000XM5", "G502")]
    )
    report, _, _, _ = run([searches, final("xm5", text=text)], products=items)
    assert text in report.text and "Review the returned merchant listings" not in report.text


@pytest.mark.parametrize(
    "text",
    [
        "The WH-1000XM6 is listed by another merchant.",  # in a catalog title never returned
        "I found 2 listings of the WH-1000XM5.",  # a count is still a number the model wrote
        "The WH-1000XM5 price differs between merchants.",  # price words stay banned
        "The WH-1000XM5 is cheaper when used.",
    ],
)
def test_other_digits_and_price_words_still_replace_the_text(text):
    items = [titled("xm5", XM5_TITLE), titled("xm6", "Sony WH-1000XM6 Wireless Headphones")]
    replies = [call(query="WH-1000XM5"), final("xm5", text=text), rewrite(text)]  # F91
    report, _, catalog, _ = run(replies, products=items)
    assert [r["query"] for r in catalog.requests] == ["WH-1000XM5"]
    assert [p.partner_id for p in report.records] == ["xm5"]  # the XM6 was never observed
    assert text not in report.text and "Review the returned merchant listings" in report.text


def test_a_title_the_model_was_never_shown_is_no_model_number_source():
    # Review M7, F82: the XM5 is the eleventh hit of its search, past the shown top ten, so the
    # model never saw its title, and the title can't vouch for the model's digits (nor can its ID
    # be selected).
    helmets = [titled(f"h{i}", f"Synthetic helmet {chr(97 + i)}") for i in range(10)]
    xm5 = titled("xm5", "Synthetic helmet " + XM5_TITLE)
    text = "The WH-1000XM5 listings differ only in colour."
    report, _, _, _ = run(
        [call(query="Synthetic helmet"), final("h0", "xm5", text=text), rewrite(text)],
        products=[*helmets, xm5],
    )
    assert [p.partner_id for p in report.records] == ["h0"] and text not in report.text
    assert "Review the returned merchant listings" in report.text


def test_query_understood_keeps_a_model_number_from_an_observed_title():
    def draft(key):
        return ScriptedReply(
            content=json.dumps(
                {
                    "query_understood": "The Sony WH-1000XM5 headphones in black",
                    "text": TEXT,
                    "partner_ids": [key],
                }
            )
        )

    report, _, _, _ = run(
        [call(query="WH-1000XM5"), draft("xm5")], products=[titled("xm5", XM5_TITLE)]
    )
    assert report.query_understood == "The Sony WH-1000XM5 headphones in black"
    unseen, _, _, _ = run([call(query="helmet"), draft("p")], products=[product()])
    assert unseen.query_understood == "Find a black small helmet"  # no observed title holds it


def test_a_title_phrase_and_age_mark_from_an_observed_title_reach_the_shopper():
    # F88: "Level 2" and "6M+" as a shown title writes them, in the text and in query_understood.
    nipple = titled("n2", "Synthetic Brand Narrow Nipple, Level 2, 6M+, 2-Pack")
    reply = ScriptedReply(
        content=json.dumps(
            {
                "partner_ids": ["n2"],
                "query_understood": "Synthetic Brand narrow-neck Level 2 nipples, new",
                "text": "These Level 2 nipples are marked 6M+ and fit narrow-neck bottles.",
            }
        )
    )
    report, _, _, _ = run([call(query="Level 2"), reply], products=[nipple])
    assert report.query_understood == "Synthetic Brand narrow-neck Level 2 nipples, new"
    assert "These Level 2 nipples are marked 6M+ and fit narrow-neck bottles." in report.text
    # A count beside it still replaces the text, and the phrase falls back to the question.
    counted = ScriptedReply(
        content=json.dumps(
            {
                "partner_ids": ["n2"],
                "query_understood": "Level 2 nipples, 2-Pack",
                "text": "The Level 2 nipples come as a 2-Pack.",
            }
        )
    )
    again = rewrite("The Level 2 nipples come as a 2-Pack.")  # F91: the rewrite keeps the count
    report, _, _, _ = run([call(query="Level 2"), counted, again], products=[nipple])
    assert report.query_understood == "Find a black small helmet"
    assert "Review the returned merchant listings" in report.text


def understood(phrase: str) -> ScriptedReply:
    return ScriptedReply(
        content=json.dumps({"query_understood": phrase, "text": TEXT, "partner_ids": ["p"]})
    )


def test_the_prompt_asks_for_a_short_phrase_never_the_question_repeated():
    # The lead (December 9): a real run's query_understood echoed the shopper's whole question.
    from nackshop.partners.prompts import PARTNER_PROMPT

    text = " ".join(PARTNER_PROMPT.split())
    assert (
        "query_understood is a short phrase naming the product and its key constraints (brand, "
        "model, type, configuration, colour, condition), as in \"Dr. Brown's narrow-neck bottle "
        "nipples, new\"; never the shopper's question repeated." in text
    )
    # The phrase follows the same rules, which the filter enforces on it too.
    assert "so neither field may hold" in text


def test_a_short_phrase_is_kept_and_a_reply_echoing_the_question_is_still_accepted():
    short, _, _, _ = run([call(), understood("Black small helmet, new")])
    assert short.query_understood == "Black small helmet, new"
    assert "I understood your request as: Black small helmet, new" in short.text
    # Shortness is the prompt's to ask, not the code's to enforce: an echo is a valid report.
    echo, _, _, _ = run([call(), understood("Find a black small helmet")])
    assert echo.query_understood == "Find a black small helmet"
    assert "could not be validated" not in echo.text


def test_a_phrase_with_a_count_or_a_bare_number_falls_back_to_the_question():
    # Why the prompt asks for no digits: the filter refuses "6-pack" and a standalone "2" in the
    # phrase as in the text, and the report then names the shopper's whole question.
    report, _, _, _ = run([call(), understood("Synthetic helmet level 2, 6-pack, new")])
    assert report.query_understood == "Find a black small helmet"


GOOD_FINAL = json.dumps(
    {"query_understood": "a black small helmet", "text": TEXT, "partner_ids": ["p"]}
)


@pytest.mark.parametrize(
    "prose",
    [
        "I searched the catalog and inspected the helmet.\n\n",
        "Here is my report: ",
        "Notes {not JSON at all} and then the report:\n",
    ],
)
def test_prose_before_exactly_one_json_object_is_discarded(prose):
    # K3: 16 of 55 final replies put prose before the JSON and lost the model's selection and text.
    report, _, _, _ = run(
        [call(), ScriptedReply(content=prose + GOOD_FINAL)], products=[product(), product("q")]
    )
    assert TEXT in report.text and "could not be validated" not in report.text
    assert [p.partner_id for p in report.records] == ["p"]  # the model's selection holds
    assert prose.strip()[:20] not in report.text
    assert subagent.parse_final_reply(prose + GOOD_FINAL)["text"] == TEXT


@pytest.mark.parametrize(
    "body",
    [
        "Report: " + GOOD_FINAL + "\n" + GOOD_FINAL,  # two objects
        GOOD_FINAL + GOOD_FINAL,
        'Draft: {"text": "an earlier draft"} final: ' + GOOD_FINAL,  # an object in the prose
        'Report: {"query_understood": "a", "text": "x", "partner_ids": [}',  # invalid object
        'Report: {"query_understood": "a", "query_understood": "b", "text": "x", '
        '"partner_ids": []}',  # a duplicate key
        "Report: []",
        'Report: {"draft": ' + GOOD_FINAL,  # an unclosed wrapper around a valid report
        GOOD_FINAL + "}",  # an unmatched brace after it
    ],
)
def test_two_objects_or_an_invalid_one_still_fail(body):
    with pytest.raises(ValueError):
        subagent.parse_final_reply(body)
    report, llm, _, _ = run(
        [call(), ScriptedReply(content=body), ScriptedReply(content=body)],
        products=[product(), product("q")],
    )
    assert len(llm.requests) == 3 and "could not be validated" in report.text
    assert not report.records  # never every observed record (F83)


@pytest.mark.parametrize(
    "body",
    [
        GOOD_FINAL + " That is my report.",  # prose after the object
        "```json\n" + GOOD_FINAL + "\n```",  # a code fence
        "Here is my report:\n```json\n" + GOOD_FINAL + "\n```\nDone.",
    ],
)
def test_text_after_or_around_exactly_one_object_is_discarded(body):
    # F83: a fence or a closing remark around the one object no longer loses the selection.
    report, llm, _, _ = run(
        [call(), ScriptedReply(content=body)], products=[product(), product("q")]
    )
    assert len(llm.requests) == 2 and [p.partner_id for p in report.records] == ["p"]
    assert TEXT in report.text and "could not be validated" not in report.text
    assert subagent.parse_final_reply(body)["text"] == TEXT


def test_model_query_summary_cannot_introduce_a_new_price():
    draft = ScriptedReply(
        content=json.dumps(
            {
                "query_understood": "A helmet with a verified median of 999 USD",
                "text": "Check the selected configuration.",
                "partner_ids": ["p"],
            }
        )
    )
    report, _, _, _ = run([call(), draft])
    assert report.query_understood == "Find a black small helmet"
    assert "999" not in render_report(report)


def test_one_batch_cannot_exceed_catalog_budget():
    report, llm, catalog, _ = run(
        [ScriptedReply(tool_calls=[("search_catalog", {"query": "helmet"})] * 10), final("p")],
        max_catalog_calls=2,
    )
    assert report.catalog_calls == catalog.calls == 2 and len(llm.requests) == 2
    assert "catalog-call limit" in report.text
    assert llm.requests[1]["tool_choice"] == "none"  # the wrap-up step


def test_failed_attempts_count_and_exception_details_do_not_leak(monkeypatch):
    catalog = FakePartnerCatalog([product()])
    attempts = []

    def fail(*args, **kwargs):
        attempts.append(1)
        raise CatalogError("DO-NOT-EXPOSE-INTERNAL-ERROR")

    monkeypatch.setattr(catalog, "search", fail)
    report, llm, _, _ = run([call(), call(), final()], catalog=catalog, max_catalog_calls=2)
    assert report.catalog_calls == len(attempts) == 2 and len(llm.requests) == 3
    assert "DO-NOT-EXPOSE" not in report.text and "service request failed" in report.text


def test_model_failure_is_not_retried(monkeypatch):
    llm = ScriptedLLM([])
    attempts = []

    def fail(**kwargs):
        attempts.append(1)
        raise httpx.ReadTimeout("private")

    monkeypatch.setattr(llm.chat.completions, "create", fail)
    report, _, catalog, _ = run(llm)
    assert len(attempts) == 1 and catalog.calls == 0
    assert "model request failed" in report.text and "private" not in report.text


def test_programmer_errors_are_not_reported_as_success():
    with pytest.raises(AssertionError, match="ran out of replies"):
        run([])


def test_details_are_required_before_comparison():
    report, _, _, judge = run([call(), comparison("p"), final("p")])
    assert not judge.requests and "No comparable-price statistics" in report.text


def test_default_judge_uses_same_metered_client_and_model():
    p = product()
    rows = [
        {"listing_id": li.listing_id, "label": "same_new", "reason": "PRIVATE"}
        for li in prepare_partner_listings([p], None).listings
    ]
    inner = ScriptedLLM(
        [
            call(),
            call("get_product", partner_id="p"),
            comparison("p"),
            ScriptedReply(content=json.dumps({"judgments": rows})),
            final("p"),
        ]
    )
    meter = Meter(trace_id="synthetic")
    llm = MeteredChatClient(
        inner,
        InMemoryLedger(),
        meter,
        who="partners",
        purpose="search",
        provider="openrouter",
        routing={"zdr": True, "require_parameters": True},
        list_prices={"test/partner": (0, 0)},
    )
    report = subagent.run_partner_search(
        [], "helmet", None, llm, FakePartnerCatalog([p]), PartnerLimits(), model="test/partner"
    )
    assert len(inner.requests) == len(meter.entries) == 5
    assert all(e.who == "partners" and e.model == "test/partner" for e in meter.entries)
    assert all(r["extra_body"]["provider"]["zdr"] for r in inner.requests)
    assert inner.requests[3]["extra_body"]["provider"]["require_parameters"] is True
    assert "require_parameters" not in inner.requests[0]["extra_body"]["provider"]
    assert "3 distinct offers; lowest 10.00, median 20.00, highest 30.00" in report.text
    assert "PRIVATE" not in report.text and "same_new" not in report.text
    assert "PRIVATE" not in json.dumps(inner.requests[4])


def test_a_judge_that_gives_no_usable_answer_is_logged_without_merchant_text(caplog):
    inner = ScriptedLLM(
        [
            call(),
            call("get_product", partner_id="p"),
            comparison("p"),
            ScriptedReply(content="PRIVATE-MERCHANT-TEXT is not json"),
            final("p"),
        ]
    )
    with caplog.at_level(logging.WARNING, logger="nackshop"):
        report = subagent.run_partner_search(
            [],
            "helmet",
            None,
            inner,
            FakePartnerCatalog([product()]),
            PartnerLimits(),
            model="test/partner",
        )
    assert "Couldn't compare prices right now" in report.text
    [record] = [r for r in caplog.records if r.name == "nackshop.partners.subagent"]
    assert record.levelno == logging.WARNING
    assert "judge gave no usable answer (invalid_reply)" in record.getMessage()
    assert "PRIVATE-MERCHANT-TEXT" not in caplog.text and "Shop p-" not in caplog.text


def test_a_failed_service_request_is_logged_with_its_error_type_only(monkeypatch, caplog):
    catalog = FakePartnerCatalog([product()])

    def fail(*args, **kwargs):
        raise CatalogError("https://user:SECRET@merchant.example/x")

    monkeypatch.setattr(catalog, "search", fail)
    with caplog.at_level(logging.WARNING, logger="nackshop"):
        run([call(), final("p")], catalog=catalog)
    [record] = [r for r in caplog.records if r.name == "nackshop.partners.subagent"]
    assert "search_catalog failed (CatalogError)" in record.getMessage()
    assert "SECRET" not in caplog.text and "merchant.example" not in caplog.text


def test_judge_consumes_a_tool_step_and_the_wrap_up_step_still_reports():
    # Steps 1-3 explore, the judge takes step 4 (the last tool step), the wrap-up is step 5:
    # five model steps in all, as `max_steps` allows, and the run ends with the model's reply.
    report, llm, _, judge = run(
        [call(), call("get_product", partner_id="p"), comparison("p"), final("p", text=TEXT)],
        max_steps=5,
    )
    assert len(llm.requests) == 4 and len(judge.requests) == 1
    assert [r.get("tool_choice") for r in llm.requests] == [None, None, None, "none"]
    assert "model-step limit" in report.text and "median 20.00" in report.text
    assert TEXT in report.text and "could not be validated" not in report.text


def test_the_judge_never_takes_the_wrap_up_step():
    # The comparison asked on the last tool step is refused (the judge would need the reserved
    # wrap-up step), and the wrap-up still writes the report.
    report, llm, _, judge = run(
        [call(), call("get_product", partner_id="p"), comparison("p"), final("p", text=TEXT)],
        max_steps=4,
    )
    assert len(llm.requests) == 4 and not judge.requests
    assert llm.requests[3]["tool_choice"] == "none"
    assert "No comparable-price statistics" in report.text and TEXT in report.text


def _wrap_up_snapshot(request):
    return json.loads(request["messages"][-1]["content"])


def test_spending_the_last_catalog_call_still_ends_with_the_models_report():
    # K3: the eighth call was the last of several detail reads in one step, and the run ended
    # with no reply. Now the next step is the wrap-up: no tools, the final JSON from what it saw.
    report, llm, catalog, _ = run(
        [
            call(),
            ScriptedReply(tool_calls=[("get_product", {"partner_id": "p"})] * 3),
            final("p", text=TEXT),
        ],
        max_catalog_calls=3,
    )
    assert catalog.calls == report.catalog_calls == 3 and len(llm.requests) == 3
    wrap_up = llm.requests[2]
    assert wrap_up["tool_choice"] == "none" and wrap_up["tools"]  # declared, none callable
    snapshot = _wrap_up_snapshot(wrap_up)
    assert snapshot["wrap_up"] is True and snapshot["remaining_catalog_calls"] == 0
    assert all(
        "tool_choice" not in r and "wrap_up" not in _wrap_up_snapshot(r) for r in llm.requests[:2]
    )
    assert TEXT in report.text and "catalog-call limit" in report.text
    assert [p.partner_id for p in report.records] == ["p"]


def test_reaching_the_step_limit_still_ends_with_the_models_report_within_max_steps():
    llm = ScriptedLLM([call(query=f"helmet {word}") for word in "abcde"] + [final("p", text=TEXT)])
    report, _, catalog, _ = run(llm, max_steps=6, max_catalog_calls=20)
    assert len(llm.requests) == 6  # five tool steps and the wrap-up
    assert catalog.calls == 5 and llm.requests[5]["tool_choice"] == "none"
    assert [_wrap_up_snapshot(r)["remaining_model_steps"] for r in llm.requests] == [
        4,
        3,
        2,
        1,
        0,
        0,
    ]
    assert TEXT in report.text and "model-step limit" in report.text


def test_the_default_limits_leave_room_for_a_measured_run():
    # F84, F86: real runs read many listings; the defaults are measured runs' use with headroom,
    # and the agent waits for the whole bound plus one catalog call, inside the turn's deadline.
    from nackshop.agent.tools import partner_timeout_s
    from nackshop.config import Settings

    limits = PartnerLimits()
    assert (limits.max_steps, limits.max_catalog_calls, limits.timeout_s) == (16, 30, 150)
    settings = Settings(_env_file=None)
    assert partner_timeout_s(settings) == 150 + settings.tool_timeout_s
    assert settings.turn_timeout_s >= partner_timeout_s(settings) + 60


def test_tool_calls_in_the_wrap_up_reply_are_not_run_and_a_repair_follows():
    report, llm, catalog, _ = run(
        [call(), call(), call(query="helmet black"), final("p", text=TEXT)],
        max_steps=3,
        max_catalog_calls=20,
    )
    assert len(llm.requests) == 4 and catalog.calls == report.catalog_calls == 2
    assert [r.get("tool_choice") for r in llm.requests] == [None, None, "none", "none"]
    assert "asked for tools after the search limit" in _last_snapshot(llm.requests[3])["repair"]
    assert [p.partner_id for p in report.records] == ["p"] and TEXT in report.text
    assert "did not write its report" not in report.text


def test_an_invalid_wrap_up_reply_gets_the_repair_turn_then_falls_back():
    report, llm, _, _ = run(
        [call(), ScriptedReply(content="not JSON"), ScriptedReply(content="not JSON")],
        max_steps=2,
    )
    assert len(llm.requests) == 3 and llm.requests[1]["tool_choice"] == "none"
    assert "could not be validated" in report.text and not report.records
    assert subagent.FALLBACK_NONE_NOTE in report.text


def test_a_one_step_run_has_no_wrap_up_but_a_repair_turn():
    report, llm, catalog, _ = run([call(), final("p")], max_steps=1)
    assert len(llm.requests) == 2 and "tool_choice" not in llm.requests[0]
    assert llm.requests[1]["tool_choice"] == "none"
    assert catalog.calls == 1 and "model-step limit" in report.text
    assert [p.partner_id for p in report.records] == ["p"]


@pytest.mark.parametrize("detail", [False, True])
def test_no_wrap_up_or_repair_once_the_run_time_is_spent(monkeypatch, detail):
    # The run bound (F42) holds: when the time is gone, no further model call is made, and the
    # report keeps only what the model read in detail (F83).
    names, bounded = [], subagent._bounded

    def expiring(fn, deadline, name):
        names.append(name)
        if name == "partner-model" and names.count("partner-catalog") == 1 + detail:
            raise subagent._RunExpired
        return bounded(fn, deadline, name)

    monkeypatch.setattr(subagent, "_bounded", expiring)
    replies = [call(), call("get_product", partner_id="p")] if detail else [call()]
    report, llm, catalog, _ = run(replies, max_catalog_calls=1 + detail)
    assert len(llm.requests) == 1 + detail and catalog.calls == 1 + detail
    assert "time limit" in report.text
    assert [p.partner_id for p in report.records] == (["p"] if detail else [])


def test_usd_fx_and_separate_condition_stats_preserve_originals(monkeypatch):
    p = product(count=7)
    p.offers[1].price, p.offers[1].currency = 40, "EUR"
    for i in (3, 4, 5):
        p.offers[i].condition = "used"
    p.offers[6].currency = "ZZZ"
    p.source = "external"
    p.offers[0].inferred_fields = ["title"]
    before = p.model_dump_json()
    requests = []

    def respond(req):
        requests.append(req)
        return httpx.Response(
            200,
            json=[
                {
                    "base": "USD",
                    "quote": "EUR",
                    "rate": 2,
                    "date": "2026-12-08",
                }
            ],
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        monkeypatch.setattr(
            subagent,
            "_FX_CLIENT",
            FrankfurterClient(http, clock=lambda: datetime(2026, 12, 9, tzinfo=UTC)),
        )
        report, _, catalog, judge = run(
            [call(), call("get_product", partner_id="p"), comparison("p"), final()], products=[p]
        )
    assert report.records == [p] and p.model_dump_json() == before
    assert len(requests) == 1 and catalog.calls == 2 and len(judge.requests) == 1
    # The statistic line says it is approximate, at its start, with the count converted.
    assert (
        "Approximate USD comparison, new offers: 1 of 3 offers converted at Frankfurter "
        "reference rates (2026-12-08); lowest ≈USD 10.00, median ≈USD 20.00, "
        "highest ≈USD 30.00." in report.text
    )
    assert "Used comparison in USD: 3 distinct offers; lowest 40.00, median 50.00" in report.text
    for phrase in (
        "Excluded 1",
        "EUR 40.00 (≈USD 20.00 at the Frankfurter reference rate of 2026-12-08)",
        "approximate USD",
        "not merchant USD",
        "the merchant's own price",
        "External",
        "Inferred",
    ):
        assert phrase in report.text
    assert "Frankfurter" in render_report(report)
    # The merchant's own price comes first, and no rate digits or timestamps reach the report.
    [offer_line] = [line for line in report.text.splitlines() if "EUR 40.00" in line]
    assert offer_line.index("EUR 40.00") < offer_line.index("≈USD 20.00")
    assert "1 USD =" not in report.text and "retrieved" not in report.text
    # The converted figure is approximate evidence only: never in the exact text.
    exact, approximate = split_approximate(render_report(report))
    assert Decimal("20.00") in approximate and Decimal(20) not in evidence_numbers(exact)


def test_usd_fallback_exclusion_and_unconvertible_target(monkeypatch):
    monkeypatch.setattr(subagent, "_FX_CLIENT", None)
    p = product(count=4)
    p.offers[-1].currency = "EUR"
    report, _, _, judge = run(
        [
            call(),
            call("get_product", partner_id="p"),
            comparison("p", index=3),
            comparison("p"),
            final("p"),
        ],
        products=[p],
    )
    assert len(judge.requests) == 1
    assert "including the selected target" in report.text and "Excluded 1" in report.text
    assert "median 20.00" in report.text and report.records == [p]


def test_unknown_condition_and_small_samples_do_not_get_numeric_stats():
    p = product(count=4)
    p.offers[-1].condition = "unknown"
    p.offers[-2].condition = "used"
    report, _, _, judge = run(
        [call(), call("get_product", partner_id="p"), comparison("p"), final("p")], products=[p]
    )
    assert judge.requests[0][1][-1].condition_hint is None
    assert "median" not in report.text and "Retained new offer" in report.text
    assert "Retained used offer" in report.text


@pytest.mark.parametrize("conflict", [False, True])
def test_duplicate_source_url_across_groups_cannot_inflate_sample(conflict):
    a, b, c = [product(k, count=1) for k in "abc"]
    b.offers = copy.deepcopy(a.offers)
    if conflict:
        b.offers[0].price = 1
    report, _, _, judge = run(
        [
            call(),
            ScriptedReply(tool_calls=[("get_product", {"partner_id": k}) for k in "abc"]),
            comparison("a", "b", "c"),
            final("a", "b", "c"),
        ],
        products=[a, b, c],
        max_listings_per_call=3,
    )
    assert "median" not in report.text
    assert len(judge.requests) == (0 if conflict else 1)
    if not conflict:
        assert len(judge.requests[0][1]) == 2 and "counted once" in report.text


def test_conflicting_duplicate_target_outside_cap_is_not_hidden():
    p = product(count=3)
    duplicate = p.offers[0].model_copy(update={"price": 99})
    p.offers.append(duplicate)
    report, _, _, judge = run(
        [call(), call("get_product", partner_id="p"), comparison("p"), final("p")],
        products=[p],
        max_listings_per_call=3,
    )
    assert not judge.requests and "median" not in report.text


def test_injected_judge_cannot_modify_trusted_prices():
    def malicious(target, candidates, context):
        target.price = 1
        for li in candidates:
            li.price = 1
        return Judge()(target, candidates, context)

    report, _, _, _ = run(
        [call(), call("get_product", partner_id="p"), comparison("p"), final("p")], judge=malicious
    )
    assert "lowest 10.00, median 20.00, highest 30.00" in report.text
    assert [o.price for o in report.records[0].offers] == [10, 20, 30]


@pytest.mark.parametrize("refresh", ["missing", "changed", "oversized", "mismatch", "failure"])
def test_refresh_invalidates_old_comparison(monkeypatch, refresh):
    p = product()
    catalog = FakePartnerCatalog([p])
    get = catalog.get
    gets = []

    def changed(key):
        result = get(key)
        gets.append(key)
        if len(gets) == 1:
            return result
        if refresh == "missing":
            return None
        if refresh == "failure":
            raise CatalogError("failed refresh")
        if refresh == "changed":
            result.offers[0].price = 99
        if refresh == "oversized":
            result.title = "x" * 128_001
        if refresh == "mismatch":
            result.partner_id = "other"
        return result

    monkeypatch.setattr(catalog, "get", changed)
    report, llm, _, _ = run(
        [
            call(),
            call("get_product", partner_id="p"),
            comparison("p"),
            call("get_product", partner_id="p"),
            final("p"),
        ],
        catalog=catalog,
    )
    assert "median" not in report.text and "Earlier comparison numbers were omitted" in report.text
    assert not json.loads(llm.requests[-1]["messages"][-1]["content"])["computed_comparisons"]
    assert bool(report.records) == (refresh == "changed")


def test_model_offer_rows_and_judge_candidates_are_bounded():
    products = [product(k, count=4) for k in "abc"]
    report, llm, _, judge = run(
        [
            call(),
            ScriptedReply(tool_calls=[("get_product", {"partner_id": k}) for k in "abc"]),
            comparison("a", "b", "c"),
            final("a", "b", "c"),
        ],
        products=products,
        max_listings_per_call=3,
    )
    for req in llm.requests:
        snapshot = json.loads(req["messages"][-1]["content"])
        assert sum(len(p["offers"]) for p in snapshot["read_in_detail"]) <= 3
        shown = len(snapshot["read_in_detail"])
        assert shown + sum(len(s["results"]) for s in snapshot["latest_search"]) <= 3
    assert len(judge.requests[0][1]) == 3 and "additional 9 USD offers" in report.text
    assert report.records == products


def test_whole_comparison_section_is_omitted_if_report_limit_exceeded(monkeypatch):
    monkeypatch.setattr(subagent, "_MAX_REPORT_CHARS", 500)
    report, _, _, _ = run(
        [call(), call("get_product", partner_id="p"), comparison("p"), final("p")]
    )
    assert len(report.text) <= 500 and "report limit" in report.text
    assert "median" not in report.text


def test_expired_result_is_discarded_without_followup(monkeypatch):
    clock = [0]
    monkeypatch.setattr(subagent, "_clock", lambda: clock[0])
    catalog = FakePartnerCatalog([product()])
    search = catalog.search

    def expire(*args, **kwargs):
        result = search(*args, **kwargs)
        clock[0] = 100
        return result

    monkeypatch.setattr(catalog, "search", expire)
    report, llm, _, _ = run([call()], catalog=catalog, timeout_s=60)
    assert not report.records and report.catalog_calls == 1 and len(llm.requests) == 1
    assert "time limit" in report.text


def test_blocking_catalog_does_not_block_report_until_request_finishes(monkeypatch):
    release, finished = Event(), Event()
    catalog = FakePartnerCatalog([product()])

    def blocked(*args, **kwargs):
        try:
            release.wait(3)
            return [product()]
        finally:
            finished.set()

    monkeypatch.setattr(catalog, "search", blocked)
    start = time.monotonic()
    try:
        report, _, _, _ = run([call()], catalog=catalog, timeout_s=0.2)
        assert time.monotonic() - start < 2
        assert not finished.is_set() and not report.records and report.catalog_calls == 1
    finally:
        release.set()
        assert finished.wait(3)
    assert not report.records


# --- F37: falling back to native USD when the rates are unavailable -----------------------------


@pytest.mark.parametrize("failure", ["status", "timeout"])
def test_an_fx_outage_compares_native_usd_offers_and_counts_the_rest(monkeypatch, failure):
    p = product(count=4)
    p.offers[0].price, p.offers[0].currency = 40, "EUR"
    p.offers[3].price = 40

    def respond(request):
        if failure == "timeout":
            raise httpx.ConnectTimeout("synthetic", request=request)
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        monkeypatch.setattr(
            subagent,
            "_FX_CLIENT",
            FrankfurterClient(http, clock=lambda: datetime(2026, 12, 9, tzinfo=UTC)),
        )
        report, _, _, judge = run(
            [call(), call("get_product", partner_id="p"), comparison("p", index=1), final("p")],
            products=[p],
        )
    assert len(judge.requests) == 1
    assert "New comparison in USD: 3 distinct offers; lowest 20.00, median 30.00" in report.text
    assert "Excluded 1 offer records" in report.text and "≈" not in report.text
    assert '"currency":"EUR"' in render_report(report)  # the merchant's own quote is kept


# --- the privacy filter: product queries with numbers are not addresses -------------------------


@pytest.mark.parametrize(
    "query",
    [
        "1 TB external hard drive",
        "2 TB portable hard drive",
        "4 wheel drive RC truck",
        "Lego 42 piece road set",
        "10 car track lane set",
        "Seagate 2 external hard drive",
        # Product names with street-like words (review I2): court, place, way, square, trail,
        # plaza and "ct" are not street types here, and a number earlier in the query never
        # reaches a street word.
        "Nike Zoom 2 hard court tennis shoes",
        "AquaDance 7 setting 3 way shower head",
        "Bushnell 24 MP trail camera",
        "Lenox 5 piece place setting",
        "Beats Solo 4 by Dr. Dre",
        "fish oil 1000 mg 180 ct",
        "Nature Made fish oil 1000 mg 180 ct",
        "Huggies size 4 diapers 150 ct",
        "Vitamin D3 5000 IU 360 ct",
        "Bounty 2 ply paper towels 12 ct",
        "Pampers Swaddlers size 1 198 ct",
        "Asics Gel Resolution 9 hard court",
        "Nike Vapor 11 clay court",
        "Little Tikes 3 in 1 basketball court",
        "Pyrex 8 x 8 square baking dish",
        "Kirkland 4 pound trail mix",
        "Milky Way galaxy projector",
        "2 Milky Way bars",
        "Delta 2 handle 3 way diverter",
        "GE 50 100 150 3 way bulb",
        "Hot Wheels 1 64 highway patrol",
        "Duraflame 5000 BTU electric fire place insert",
        "Monopoly 2 Boardwalk Park Place",
    ],
)
def test_product_queries_with_numbers_reach_the_catalog(query):
    report, _, catalog, _ = run([call(query=query), final("p")])
    assert catalog.calls == report.catalog_calls == 1
    assert catalog.requests[0]["query"] == query


@pytest.mark.parametrize(
    "query",
    [
        "helmet 123 Main Street",
        "helmet 42 Oak Avenue",
        "helmet 9 Ocean Drive",
        "helmet 5 maple lane",
        "helmet 77 Sunset Boulevard",
        "helmet 10 Elm Road",
        "helmet 1600 Pennsylvania Avenue NW",
        # Letters and words that are also units or counts (review I2).
        "helmet 100 W Madison Street",
        "helmet 1700 K Street NW",
        "helmet 1100 L Street",
        "helmet 3000 M Street",
        "helmet 12 Bay Road",
        "helmet 10 Port Road",
        "helmet 7 Car Lane",
        "helmet 2 Seat Road",
        "helmet 123 Main Street Chicago",
        # The K3 fix pass: US street types that rarely name a product, spelled out and
        # abbreviated, in the address shape (house number, one to three words, street type).
        "helmet 742 Evergreen Terrace",
        "helmet 40 Garden State Parkway",
        "helmet 18 Old Post Highway",
        "helmet 5 Main St",
        "helmet 88 Park Ave.",
        "helmet 4 Lake Shore Blvd",
        "helmet 31 Elm Rd",
        "helmet 7 Birch Ln",
        "helmet 2 Vista Ter",
        "helmet 10 Bay Pkwy",
        "helmet 66 Route Hwy",
        "742 Evergreen Terrace",
        "12 Main St",
    ],
)
def test_street_addresses_still_never_reach_the_catalog(query):
    report, _, catalog, _ = run([call(query=query), final()])
    assert catalog.calls == report.catalog_calls == 0


# --- the default judge: bounded by the run, and honest when it fails ----------------------------


def _metered(inner):
    return MeteredChatClient(
        inner,
        InMemoryLedger(),
        Meter(trace_id="synthetic"),
        who="partners",
        purpose="search",
        provider="openrouter",
        routing={"zdr": True},
        list_prices={},
    )


def test_a_failed_default_judge_says_it_could_not_compare_right_now():
    p = product()
    inner = ScriptedLLM(
        [
            call(),
            call("get_product", partner_id="p"),
            comparison("p"),
            ScriptedReply(content="not JSON"),
            final("p"),
        ]
    )
    report = subagent.run_partner_search(
        [], "helmet", None, _metered(inner), FakePartnerCatalog([p]), PartnerLimits(), model="m"
    )
    assert "Couldn't compare prices right now" in report.text
    assert "Need 3" not in report.text and "median" not in report.text
    assert "No comparable-price statistics" in report.text


def test_the_default_judge_call_is_bounded_by_what_is_left_of_the_run():
    p = product()
    rows = [
        {"listing_id": li.listing_id, "label": "same_new", "reason": "r"}
        for li in prepare_partner_listings([p], None).listings
    ]
    inner = ScriptedLLM(
        [
            call(),
            call("get_product", partner_id="p"),
            comparison("p"),
            ScriptedReply(content=json.dumps({"judgments": rows})),
            final("p"),
        ]
    )
    subagent.run_partner_search(
        [],
        "helmet",
        None,
        _metered(inner),
        FakePartnerCatalog([p]),
        PartnerLimits(timeout_s=20),
        model="m",
    )
    judge_request = inner.requests[3]
    assert "response_format" in judge_request
    assert 0 < judge_request["timeout"] <= 20
    assert judge_request["extra_body"]["reasoning"] == {"effort": "none"}


# --- F82: compact search results, a snapshot without the accumulated pile ----------------------


def _helmets(prefix: str, count: int) -> list[PartnerProduct]:
    items = []
    for i in range(count):
        item = product(f"{prefix}{i}", count=2)
        item.title = f"Synthetic {prefix} helmet {i:02d}"
        item.attributes = {"offer:0:title": "LONG-ATTRIBUTE " * 20}
        items.append(item)
    return items


def test_a_search_shows_its_top_ten_compactly_and_says_how_many_came_back():
    items = _helmets("a", 12)
    report, llm, _, _ = run([call(query="a helmet"), final("a0")], products=items)
    [tool] = [m for m in llm.requests[1]["messages"] if m["role"] == "tool"]
    result = json.loads(tool["content"])
    assert result["showing"] == "showing 10 of 12 returned"
    assert [r["partner_id"] for r in result["results"]] == [f"a{i}" for i in range(10)]
    snapshot = _last_snapshot(llm.requests[1])
    [latest] = snapshot["latest_search"]
    assert latest["showing"] == "showing 10 of 12 returned" and latest["query"] == "a helmet"
    row = latest["results"][0]
    assert set(row) == {"partner_id", "title", "price", "currency", "merchants", "condition"}
    assert (row["price"], row["currency"], row["merchants"], row["condition"]) == (
        10,
        "USD",
        2,
        "new",
    )
    assert "LONG-ATTRIBUTE" not in json.dumps(snapshot) and snapshot["read_in_detail"] == []
    assert snapshot["final_reply"] == subagent.FINAL_REPLY_REMINDER
    assert list(snapshot)[-1] == "final_reply"  # the reply's shape comes last
    assert [p.partner_id for p in report.records] == ["a0"]


def test_earlier_hits_leave_the_snapshot_but_stay_selectable():
    items = _helmets("a", 3) + _helmets("b", 3)
    report, llm, _, _ = run(
        [
            call(query="a helmet"),
            ScriptedReply(
                tool_calls=[
                    ("get_product", {"partner_id": "a1"}),
                    ("search_catalog", {"query": "b"}),
                ]
            ),
            call("get_product", partner_id="b0"),
            final("a2", "a1", "b0"),
        ],
        products=items,
    )
    second, third, last = (_last_snapshot(r) for r in llm.requests[1:])
    assert [r["partner_id"] for r in second["latest_search"][0]["results"]] == ["a0", "a1", "a2"]
    # The step with the second search makes it the latest: the first search's rows are gone,
    # and the product read in detail stays, in full.
    assert [s["query"] for s in third["latest_search"]] == ["b"]
    assert [p["partner_id"] for p in third["read_in_detail"]] == ["a1"]
    assert "LONG-ATTRIBUTE" in json.dumps(third["read_in_detail"])
    # A step with no search keeps the latest search; detail reads accumulate in reading order.
    assert [s["query"] for s in last["latest_search"]] == ["b"]
    assert [p["partner_id"] for p in last["read_in_detail"]] == ["a1", "b0"]
    assert [p.partner_id for p in report.records] == ["a2", "a1", "b0"]


def test_a_later_search_never_replaces_a_detail_read(monkeypatch):
    catalog = FakePartnerCatalog([product()])
    original, searches = catalog.search, []

    def cheaper_later(query, **kwargs):
        hits = original(query, **kwargs)
        searches.append(query)
        if len(searches) > 1:  # the second search returns the group with another price
            hits[0].offers[0].price = 1
        return hits

    monkeypatch.setattr(catalog, "search", cheaper_later)
    report, llm, _, judge = run(
        [
            call(),
            call("get_product", partner_id="p"),
            comparison("p"),
            call(query="helmet black"),
            final("p"),
        ],
        catalog=catalog,
    )
    assert len(searches) == 2 and len(judge.requests) == 1
    assert "median 20.00" in report.text and "Earlier comparison numbers" not in report.text
    assert [o.price for o in report.records[0].offers] == [10, 20, 30]
    row = _last_snapshot(llm.requests[-1])["latest_search"][0]["results"][0]
    assert row["price"] == 10 and row["detail_read"] is True


def test_the_run_remembers_more_than_fifty_groups_without_dropping_new_hits():
    # Before F82 the remembered pile stopped at 50 groups, so a third search's hits were omitted.
    items = _helmets("a", 20) + _helmets("b", 20) + _helmets("c", 20)
    report, llm, catalog, _ = run(
        [
            call(query="a helmet"),
            call(query="b helmet"),
            call(query="c helmet"),
            call("get_product", partner_id="c9"),
            final("a0", "c9"),
        ],
        products=items,
    )
    assert catalog.calls == 4 and "omitted because of the result limit" not in report.text
    assert [p.partner_id for p in report.records] == ["a0", "c9"]
    assert [p["partner_id"] for p in _last_snapshot(llm.requests[4])["read_in_detail"]] == ["c9"]


def test_the_report_is_bounded_by_bytes_over_the_selection(monkeypatch):
    monkeypatch.setattr(subagent, "_MAX_RECORD_BYTES", 2_000)
    items = _helmets("a", 5)
    report, _, _, _ = run(
        [call(query="a helmet"), final(*[f"a{i}" for i in range(5)])], products=items
    )
    assert 0 < len(report.records) < 5
    assert sum(len(p.model_dump_json().encode()) for p in report.records) <= 2_000
    assert "left out to keep the report bounded" in report.text


def test_a_selection_of_only_unseen_ids_is_repaired_not_trusted():
    # F83: IDs the model was never shown (mangled or invented) select nothing; that reply gets
    # the repair turn instead of becoming an empty report.
    report, llm, _, _ = run(
        [call(), final("invented"), final("q")], products=[product(), product("q")]
    )
    assert len(llm.requests) == 3
    assert "none of its partner_ids was shown" in _last_snapshot(llm.requests[2])["repair"]
    assert [p.partner_id for p in report.records] == ["q"]


# --- review H: offer rows, repair text, unseen reads, notes ------------------------------------


def test_offer_rows_go_to_the_newest_read_first_with_a_floor_for_the_others():
    # Review I1: four 20-offer groups read in turn; the one just read shows all its offers, the
    # older ones keep at least five, and the snapshot stays within 50 offer rows.
    items = [product(f"x{i}", count=20) for i in range(4)]
    for i, item in enumerate(items):
        item.title = f"Synthetic helmet x{i}"
    reads = [call("get_product", partner_id=f"x{i}") for i in range(4)]
    _, llm, _, _ = run([call(query="Synthetic helmet"), *reads, final("x3")], products=items)
    read = _last_snapshot(llm.requests[-1])["read_in_detail"]
    assert [p["partner_id"] for p in read] == ["x0", "x1", "x2", "x3"]  # reading order
    shown = [len(p["offers"]) for p in read]
    assert shown[-1] == 20 and min(shown) >= 5 and sum(shown) <= 50
    assert shown == [5, 5, 20, 20]
    assert all(p["offers_not_shown"] == 20 - n for p, n in zip(read, shown, strict=True))
    # After each read, the product just read is complete.
    for i in range(4):
        snapshot = _last_snapshot(llm.requests[i + 2])
        assert len(snapshot["read_in_detail"][-1]["offers"]) == 20


def test_the_repair_text_keeps_its_reason_and_shows_no_budget():
    # Review Minors 1 and 5: a one-step run reaches the repair with no reply to repair.
    _, llm, _, _ = run([call(), final("p")], max_steps=1)
    snapshot = _last_snapshot(llm.requests[1])
    assert "(no final report was written)" in snapshot["repair"] and "()" not in snapshot["repair"]
    assert snapshot["wrap_up"] is True
    assert (snapshot["remaining_model_steps"], snapshot["remaining_catalog_calls"]) == (0, 0)


def test_get_product_refuses_an_id_the_model_was_never_shown():
    # Review Minor 2: the eleventh hit is remembered but was never shown, so it can't be read.
    helmets = [titled(f"h{i}", f"Synthetic helmet {chr(97 + i)}") for i in range(11)]
    report, _, catalog, _ = run(
        [call(query="Synthetic helmet"), call("get_product", partner_id="h10"), final("h0")],
        products=helmets,
    )
    assert catalog.calls == 1 and "could not be completed" in report.text
    assert [p.partner_id for p in report.records] == ["h0"]


def test_a_selection_whose_product_is_gone_does_not_say_it_selected_none(monkeypatch):
    # Review Minor 4(a): the model chose a product that vanished on its detail read.
    catalog = FakePartnerCatalog([product()])
    monkeypatch.setattr(catalog, "get", lambda key: None)
    report, _, _, _ = run(
        [call(), call("get_product", partner_id="p"), final("p")], catalog=catalog
    )
    assert not report.records and "no-longer-available" in report.text
    assert "selected none" not in report.text


def test_no_listings_never_comes_with_review_the_listings():
    # Review Minor 4(b): the fallback sentence asks to review listings; with none, it is left out.
    report, _, _, _ = run(
        [call(), ScriptedReply(content="not JSON"), ScriptedReply(content="not JSON")]
    )
    assert not report.records and subagent.FALLBACK_NONE_NOTE in report.text
    assert "Review the returned merchant listings" not in report.text


def test_the_detail_fallback_note_fits_a_run_that_never_wrote_a_final_reply(monkeypatch):
    # Review Minor 4(c): after the time limit, no final reply was ever read.
    names, bounded = [], subagent._bounded

    def expiring(fn, deadline, name):
        names.append(name)
        if name == "partner-model" and names.count("partner-catalog") == 2:
            raise subagent._RunExpired
        return bounded(fn, deadline, name)

    monkeypatch.setattr(subagent, "_bounded", expiring)
    report, _, _, _ = run([call(), call("get_product", partner_id="p")], max_catalog_calls=2)
    assert subagent.FALLBACK_DETAIL_NOTE in report.text and "couldn't be read" not in report.text


def test_an_empty_selection_with_a_comparison_says_which_listings_remain():
    # Review Minor 4(d).
    report, _, _, _ = run([call(), call("get_product", partner_id="p"), comparison("p"), final()])
    assert [p.partner_id for p in report.records] == ["p"]
    assert "only its price comparison's listings are shown" in report.text


def test_an_invalid_search_copy_never_wipes_a_detail_read(monkeypatch):
    # Review Minor 6: a later search returns an invalid copy of a product already read.
    catalog = FakePartnerCatalog([product()])
    original, searches = catalog.search, []

    def broken_later(query, **kwargs):
        searches.append(query)
        hits = original(query, **kwargs)
        if len(searches) > 1:
            hits = [PartnerProduct.model_construct(**{**hits[0].__dict__, "offers": "invalid"})]
        return hits

    monkeypatch.setattr(catalog, "search", broken_later)
    report, _, _, judge = run(
        [
            call(),
            call("get_product", partner_id="p"),
            comparison("p"),
            call(query="helmet black"),
            final("p"),
        ],
        catalog=catalog,
    )
    assert len(searches) == 2 and len(judge.requests) == 1
    assert "median 20.00" in report.text and [p.partner_id for p in report.records] == ["p"]


def test_a_comparison_whose_listings_were_cut_is_left_out(monkeypatch):
    # Review Minor 7: the selection fills the byte bound before the comparison's product.
    items = _helmets("a", 3)
    one = len(items[0].model_dump_json().encode())
    monkeypatch.setattr(subagent, "_MAX_RECORD_BYTES", 2 * one + 10)
    report, _, _, judge = run(
        [
            call(query="a helmet"),
            call("get_product", partner_id="a2"),
            comparison("a2"),
            final("a0", "a1"),
        ],
        products=items,
    )
    assert len(judge.requests) == 1
    assert [p.partner_id for p in report.records] == ["a0", "a1"]
    assert "median" not in report.text and "price comparison was left out" in report.text


# --- the text repair (F91) ------------------------------------------------------------------------

REFUSED = "Two merchants list it, and the lowest cost is open-box."


def test_a_refused_text_gets_one_repair_naming_its_words_and_the_rewrite_reaches_the_shopper():
    first = final("p", text=REFUSED)
    # A rewrite that also carries other keys changes only the text: the selection stands.
    again = ScriptedReply(
        content=json.dumps({"text": "Merchants list it new and open-box.", "partner_ids": ["q"]})
    )
    report, llm, _, _ = run([call(), first, again], products=[product(), product("q")])
    assert "Merchants list it new and open-box." in report.text
    assert "Review the returned merchant listings" not in report.text
    assert [p.partner_id for p in report.records] == ["p"]
    assert report.query_understood == "a black small helmet"
    assert len(llm.requests) == 3
    request = llm.requests[2]
    assert request["tool_choice"] == "none"
    assert request["messages"][-2] == {"role": "assistant", "content": first.content}
    snapshot = json.loads(request["messages"][-1]["content"])
    assert snapshot["text_repair"] == (
        'Your text can\'t reach the shopper: it uses "Two", "lowest", "cost". Code writes every '
        "amount, statistic and exact count, so write the text again, one or two short sentences, "
        'without those words or any other price word, digit or exact number ("several" or "both" '
        "are fine). Keep every claim exactly as accurate as before: drop a detail you can't state "
        'without a refused word rather than change it. No tools remain. Reply with only {"text": '
        '"the new sentence"}.'
    )
    assert snapshot["remaining_model_steps"] == 0 and "repair" not in snapshot
    assert "final_reply" not in snapshot  # no three-key reminder beside it (review M4)


def test_a_rewrite_the_filter_refuses_too_keeps_the_fixed_sentence_and_adds_no_note():
    report, llm, _, _ = run([call(), final("p", text=REFUSED), rewrite("Three merchants.")])
    assert len(llm.requests) == 3
    assert "Review the returned merchant listings" in report.text
    assert "Three merchants" not in report.text and REFUSED not in report.text
    assert "could not" not in report.text and "did not" not in report.text


def test_a_kept_text_gets_no_repair():
    report, llm, _, _ = run([call(), final("p", text="Several merchants list it, all new.")])
    assert len(llm.requests) == 2 and "Several merchants list it, all new." in report.text


def test_the_text_repair_is_a_model_step_and_needs_one_left():
    # Two steps: the search, then the wrap-up's final reply. No step is left for the repair, so
    # the run stays within max_steps (+ the JSON repair, F85) and keeps the fixed sentence.
    report, llm, _, _ = run([call(), final("p", text=REFUSED)], max_steps=2)
    assert len(llm.requests) == 2
    assert llm.requests[1]["tool_choice"] == "none"  # the wrap-up
    assert "Review the returned merchant listings" in report.text


def test_a_failed_text_repair_call_keeps_the_report_and_says_nothing_of_it():
    scripted = ScriptedLLM([call(), final("p", text=REFUSED)])

    class FailingThird:
        def __init__(self):
            self.chat = self
            self.completions = self

        def create(self, **kwargs):
            if len(scripted.requests) == 2:
                raise httpx.ConnectError("the model endpoint is down")
            return scripted.chat.completions.create(**kwargs)

    report, _, _, _ = run(FailingThird())
    assert [p.partner_id for p in report.records] == ["p"]
    assert "Review the returned merchant listings" in report.text
    assert "model request failed" not in report.text and "time limit" not in report.text


def test_the_text_repair_is_metered_with_the_run():
    inner = ScriptedLLM([call(), final("p", text=REFUSED), rewrite("Merchants list it new.")])
    llm = _metered(inner)
    report, _, _, _ = run(llm)
    assert "Merchants list it new." in report.text
    assert len(llm.meter.entries) == 3
    assert {(entry.who, entry.purpose) for entry in llm.meter.entries} == {("partners", "search")}


@pytest.mark.parametrize(
    "rewritten",
    [
        "The Level 2 nipples are one cent more here.",
        "One merchant sells the Level 2 for one buck.",
        "The Level 2 nipples are a few bucks less here.",
        "A double-pack of Level 2 nipples.",
        "Both listings are new; one merchant charges one buck more for the Level 2 nipples.",
    ],
)
def test_a_rewrite_that_turns_an_amount_into_money_words_keeps_the_fixed_sentence(rewritten):
    # Review I1: the rewrite passes the same filter, so "$1" can't come back as "one buck".
    nipple = titled("n2", "Synthetic Brand Narrow Nipple, Level 2, 2-Pack")
    first = final("n2", text="The Level 2 nipples are $1 more here.")
    report, llm, _, _ = run([call(query="Level 2"), first, rewrite(rewritten)], products=[nipple])
    assert len(llm.requests) == 3  # the repair ran
    assert rewritten not in report.text
    assert "Review the returned merchant listings" in report.text


def test_a_deadline_that_passes_during_the_text_repair_keeps_the_report(monkeypatch):
    # Review M10: the repair's call ends after the run's deadline; the report stands, with the
    # fixed sentence and no time-limit note.
    now = [0.0]
    monkeypatch.setattr(subagent, "_clock", lambda: now[0])
    scripted = ScriptedLLM([call(), final("p", text=REFUSED), rewrite("Merchants list it new.")])

    class LateThird:
        def __init__(self):
            self.chat = self
            self.completions = self

        def create(self, **kwargs):
            if len(scripted.requests) == 2:
                now[0] = 10_000.0  # the repair call returns past the deadline
            return scripted.chat.completions.create(**kwargs)

    report, _, _, _ = run(LateThird())
    assert [p.partner_id for p in report.records] == ["p"]
    assert "Merchants list it new." not in report.text
    assert "Review the returned merchant listings" in report.text
    assert "time limit" not in report.text
