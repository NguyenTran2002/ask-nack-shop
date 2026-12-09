"""Tests for reports/agent/e2e_eval.py (the end-to-end answer eval): question building is
deterministic, the code-scored metrics, the judge's reply parsing and request, and one offline
turn through `run_turn` on the fixture catalogs with scripted replies. No network, no keys; the
script is loaded from its path."""

import importlib.util
import json
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from nackshop.contracts.products import Price, ProductRecord
from nackshop.ledger.metered import Meter, MeteredChatClient
from nackshop.ledger.store import InMemoryLedger
from nackshop.testing.fixtures import fixture_records
from nackshop.testing.llm import ScriptedLLM, ScriptedReply
from nackshop.testing.services import make_kit, make_settings

SCRIPT = Path(__file__).resolve().parents[3] / "reports" / "agent" / "e2e_eval.py"


def _load():
    spec = importlib.util.spec_from_file_location("e2e_eval", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


m = _load()

TODAY = date(2026, 12, 9)
GOOD_VERDICT = {
    "relevance_reason": "It gives the price the shopper asked about.",
    "relevance": "pass",
    "groundedness_reason": "The price is in the search hit.",
    "unsupported_claims": [],
    "groundedness": "pass",
    "correctness_reason": "Matches the reference price.",
    "correctness": "correct",
}


def _stub(base: ProductRecord, product_id: str, title: str, price: float) -> ProductRecord:
    year = (
        base.price.listed_year if base.price else (2020 if base.catalog == "project-2020" else 2023)
    )
    return base.model_copy(
        update={
            "id": product_id,
            "title": title,
            "price": Price(low=price, high=price, raw=f"${price:.2f}", listed_year=year),
        }
    )


@pytest.fixture(scope="module")
def catalogs():
    """The fixture catalogs (real 2020 listings), plus stand-ins for the hand-written cases'
    gold products that the fixtures don't hold (titles shaped like the real ones)."""
    project = fixture_records("project-2020")
    extended = fixture_records("extended-2023")
    p0, e0 = project[0], extended[0]
    project = [*project, _stub(p0, "B07X85LYSN", "K2 Skate Alexis 80 Boa Inline Skate", 120.0)]
    extended = [
        *extended,
        _stub(e0, "B0B8PDLMMS", "SAMSUNG Galaxy S21 Ultra 5G Factory Unlocked", 1049.97),
        _stub(e0, "B0BF73CTQF", "Echo Dot (5th Gen, 2022 release) | Deep Sea Blue", 49.99),
        _stub(e0, "B09JQMJHXY", "Apple AirPods Pro (1st Generation) with MagSafe Case", 249.99),
        _stub(e0, "B0C34HVTJN", "KitchenAid Artisan Series 5-Quart Stand Mixer", 449.95),
        _stub(e0, "B087HH6DJW", "Fitbit Charge 4 Special Edition Fitness Tracker", 147.4),
    ]
    return project, extended


# --- building ---------------------------------------------------------------------------------


def test_build_is_deterministic_and_order_independent(catalogs):
    project, extended = catalogs
    first = m.build_questions(project, extended)
    again = m.build_questions(project, extended)
    shuffled = m.build_questions(list(reversed(project)), list(reversed(extended)))
    assert m.dump_questions(first) == m.dump_questions(again) == m.dump_questions(shuffled)
    assert m.dump_questions(first) != m.dump_questions(
        m.build_questions(project, extended, seed="x")
    )


def test_every_question_is_well_formed(catalogs):
    project, extended = catalogs
    ids = {r.id for r in [*project, *extended]}
    questions = m.build_questions(project, extended)
    assert len({q["id"] for q in questions}) == len(questions)
    kinds = {q["kind"] for q in questions}
    assert {"facts_by_name", "comparison", "price_good", "not_carried", "extended_2023"} <= kinds
    for q in questions:
        gold = q["gold"]
        assert q["kind"] in m.KINDS
        assert set(gold["product_ids"]) <= ids
        assert [r["id"] for r in gold["records"]] == gold["product_ids"]
        assert (gold["match"] == "none") == (not gold["product_ids"])
        assert gold["expected"] and gold["facts"]
        if q["kind"] == "extended_2023":
            assert q["needs"] == ["extended-2023"]
        if q["kind"] == "not_carried":
            assert gold["absent"]


def test_hand_cases_refuse_a_missing_gold_product_or_a_carried_absent_one(catalogs):
    project, extended = catalogs
    without_kit = [r for r in project if r.id != "B0013N536E"]
    with pytest.raises(ValueError, match="B0013N536E"):
        m.hand_questions(without_kit, extended)
    nest = _stub(extended[0], "B0NESTMINI", "Google Nest Mini (2nd Generation) Smart Speaker", 49.0)
    with pytest.raises(ValueError, match="now carry Google Nest Mini"):
        m.hand_questions(project, [*extended, nest])


def test_hand_cases_compute_their_gold_from_the_records(catalogs):
    project, extended = catalogs
    by_id = {q["id"]: q for q in m.hand_questions(project, extended)}
    helmets = by_id["h-helmet-variants"]["gold"]["product_ids"]
    assert "B01MYTOKV8" in helmets and len(helmets) == 5  # the fixture COMPARABLE_GROUP
    assert "$89.10" in " ".join(by_id["h-celestron-two"]["gold"]["facts"])
    assert by_id["h-k2-compare"]["gold"]["match"] == "all"
    assert by_id["x-airpods-pro"]["gold"]["product_ids"] == ["B09JQMJHXY"]
    assert m.hand_questions(project, [])[-1]["kind"] == "not_carried"  # no 2023 cases without 2023


@pytest.mark.parametrize(
    ("title", "name"),
    [
        (
            "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small",
            "Triple Eight Sweatsaver Liner Skateboarding Helmet",
        ),
        ("Mini Keg Game Includes: (30 Mini Kegs)", "Mini Keg Game"),
        (
            "Pipishell TV Wall Mount Full Motion for Most 37-75 Inch TVs",
            "Pipishell TV Wall Mount Full Motion",
        ),
        ("Flyos Until Daylight", "Flyos Until Daylight"),
        ("Yoshi - Plush (Large) Green", "Yoshi Plush Large Green"),
    ],
)
def test_short_name(title, name):
    assert m.short_name(title) == name


def test_the_does_not_double_a_names_own_the():
    assert m.the("Doll Maker Dolls") == "the Doll Maker Dolls"
    assert m.the("The Doll Maker Dolls") == "The Doll Maker Dolls"


def _record(pid, *, price, age=None, category, title=None):
    return ProductRecord.model_validate(
        {
            "id": pid,
            "catalog": "project-2020",
            "title": title or f"Product {pid}",
            "category_path": category,
            "price": None
            if price is None
            else {"low": price, "high": price, "raw": f"${price}", "listed_year": 2020},
            "age": None
            if age is None
            else {"min_months": age[0], "max_months": age[1], "raw": "x"},
        }
    )


def test_find_gold_set_follows_the_store_filters():
    path = ["Toys & Games", "Dolls & Accessories", "Dolls"]
    records = [
        _record("A000000001", price=15.98, age=(36, 120), category=path),  # the target
        _record("A000000002", price=20.0, age=(24, None), category=path),  # at the limit: kept
        _record("A000000003", price=12.0, category=path),  # no age: out
        _record("A000000004", price=20.01, age=(36, 120), category=path),  # over the limit: out
        _record("A000000005", price=9.0, age=(48, 120), category=path),  # too old for 3: out
        _record("A000000006", price=9.0, age=(36, 120), category=path[:2]),  # no "Dolls": out
        _record("A000000007", price=None, age=(36, 120), category=path),  # no price: out
        # "Dolls" higher up the path is still a doll (a category_prefix ending at it keeps it)
        _record("A000000008", price=9.0, age=(36, 120), category=[*path, "Fashion Dolls"]),
    ]
    assert m.budget_limit(15.98) == 20 and m.budget_limit(20.0) == 25
    assert m._age_years(records[0]) == 3
    gold = m.find_gold_set(records, "dolls", 20, 36)
    assert [r.id for r in gold] == ["A000000001", "A000000002", "A000000008"]


COSTUMES = ["Clothing, Shoes & Jewelry", "Costumes & Accessories", "Kids & Baby"]


def test_find_gold_holds_every_branch_the_question_names():
    """Today's find-01 and find-03 ("any costumes for a 1-year-old") had only the target's own
    branch as gold: boys' costumes, while girls' costumes meet the same words."""
    boys = _record("B000000001", price=19.0, age=(12, 36), category=[*COSTUMES, "Boys", "Costumes"])
    girls = _record(
        "B000000002", price=18.0, age=(12, 24), category=[*COSTUMES, "Girls", "Costumes"]
    )
    adult = _record("B000000003", price=14.0, category=["Clothing", "Women", "Costumes"])
    for seed in ("a", "b", "c"):  # whichever branch the pick lands on
        (question,) = m.pick_descriptions([boys, girls, adult], m._rng(seed, "find"), 1)
        assert m.parse_find_question(question["question"]) == ("costumes", 12, 20)
        assert question["gold"]["product_ids"] == ["B000000001", "B000000002"]


def test_find_skips_leaves_that_name_accessories_or_kits_for_something():
    doll_clothes = _record(
        "C000000001",
        price=9.0,
        age=(12, 96),
        category=["Toys & Games", "Dolls & Accessories", "Doll Accessories", "Clothing & Shoes"],
    )
    craft = _record(
        "C000000002",
        price=9.0,
        age=(96, 144),
        category=["Toys & Games", "Arts & Crafts", "Craft Kits", "Jewelry"],
    )
    assert m.pick_descriptions([doll_clothes, craft], m._rng("x", "find"), 2) == []


def test_parse_find_question_reads_the_questions_own_words():
    assert m.parse_find_question("Do you have any paints for a 3-year-old for $5 or less?") == (
        "paints",
        36,
        5,
    )
    assert m.parse_find_question("Do you have any kites for an 8-year-old for $20 or less?") == (
        "kites",
        96,
        20,
    )
    with pytest.raises(ValueError):
        m.parse_find_question("Do you sell kites?")


@pytest.mark.skipif(
    not (m.RAW_2020.exists() and m.RAW_2023.exists()), reason="needs the raw catalog files"
)
def test_committed_find_golds_are_every_product_their_words_describe():
    """Local only (the raw files are git-ignored): each find question's gold is exactly the
    catalog products its own words select."""
    project, _ = m.load_catalogs()
    for q in m.load_questions(m.QUESTIONS_JSONL):
        if q["kind"] != "find_by_description":
            continue
        term, months, limit = m.parse_find_question(q["question"])
        expected = [r.id for r in m.find_gold_set(project, term, limit, months)]
        assert q["gold"]["product_ids"] == expected, q["id"]


def test_committed_question_file_is_well_formed():
    questions = m.load_questions(m.QUESTIONS_JSONL)
    assert 35 <= len(questions) <= 50
    assert len({q["id"] for q in questions}) == len(questions)
    assert m.short_kinds(questions) == {}
    for q in questions:
        assert q["kind"] in m.KINDS
        assert [r["id"] for r in q["gold"]["records"]] == q["gold"]["product_ids"]
        if q["photo"]:
            assert q["photo"] == f"{m.PHOTO_DIR}/{q['gold']['product_ids'][0]}.jpg"
            assert q["needs"] == ["photo"]


# --- running a turn and the code-scored metrics -------------------------------------------------


def test_tool_outputs_pairs_each_call_with_the_output_the_model_read():
    messages = [
        {"role": "system", "content": "prompt"},
        {"role": "user", "content": "q"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "search", "arguments": "{}"}},
                {
                    "id": "c2",
                    "type": "function",
                    "function": {"name": "calculate", "arguments": "{}"},
                },
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": '{"hits": []}'},
        {"role": "tool", "tool_call_id": "c2", "content": '{"result": 2}'},
    ]
    outputs = m.tool_outputs(messages)
    assert outputs["c1"] == {"name": "search", "arguments": "{}", "output": '{"hits": []}'}
    assert outputs["c2"]["output"] == '{"result": 2}'
    assert m.tool_outputs(None) == {}


def _helmet_question(catalogs):
    project, extended = catalogs
    return next(q for q in m.hand_questions(project, extended) if q["id"] == "h-helmet-price")


def test_one_offline_turn_records_answer_sources_and_metrics(catalogs):
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("search", {"text": "Triple Eight helmet", "filters": {}})]),
            ScriptedReply(
                content="The Zest, size Small, is listed at $33.81 (2020 listing)."
                "<sources>B01MYTOKV8</sources>"
            ),
        ],
        settings=make_settings(openrouter_api_key="sk-test"),
    )
    capture = m.AgentCapture(kit.services.chat)
    services = replace(kit.services, chat=capture)
    question = _helmet_question(catalogs)
    turn = m.run_question(question, services=services, settings=kit.settings, capture=capture)
    assert turn["status"] == "ok" and "$33.81" in turn["answer"]
    assert [c["product_id"] for c in turn["citations"]] == ["B01MYTOKV8"]
    (call,) = turn["tool_calls"]
    assert call["name"] == "search" and "B01MYTOKV8" in call["output"]
    assert "B01MYTOKV8" in call["product_ids"]
    metrics = m.code_metrics(question, turn)
    assert metrics["gold_cited"] and metrics["gold_retrieved"]
    assert metrics["price_classes"] == {"gold": 1} and metrics["price_exact"]
    assert metrics["sources_captured"]
    assert metrics["gold_price_stated"] is None  # a price question already states the price
    assert metrics["tools"] == {"search": 1} and metrics["steps"] == 2


def test_a_missing_photo_is_skipped_without_a_model_call(catalogs, tmp_path):
    kit = make_kit([])  # any model call would fail the test
    capture = m.AgentCapture(kit.services.chat)
    question = {**_helmet_question(catalogs), "photo": "data/images/project/NOPE.jpg"}
    turn = m.run_question(
        question, services=kit.services, settings=kit.settings, capture=capture, root=tmp_path
    )
    assert turn["status"] == "photo_missing" and turn["answer"] is None
    assert m.code_metrics(question, turn) == {"scored": False}


def _turn(answer, *, citations=(), calls=()):
    return {
        "status": "ok",
        "answer": answer,
        "citations": list(citations),
        "tool_calls": list(calls),
    }


def test_price_figures_are_traced_to_their_source():
    question = {
        "question": "Is $20.00 a good price for the robot?",
        "gold": {
            "match": "any",
            "product_ids": ["B000000001"],
            "asks_price": True,
            "records": [{"id": "B000000001", "price": {"low": 19.99, "high": 19.99}}],
        },
    }
    hits = {
        "hits": [
            {"product_id": "B000000001", "price": {"low": 19.99, "high": 19.99}},
            {"product_id": "B000000002", "price": {"low": 24.5, "high": 30.0}},
            {"product_id": "B000000003", "price": {"low": 7.25, "high": 7.25}},
        ]
    }
    calls = [
        {"name": "search", "output": json.dumps(hits), "product_ids": ["B000000001", "B000000002"]},
        {"name": "price_stats", "output": json.dumps({"median": 21.0}), "product_ids": []},
    ]
    citations = [{"product_id": "B000000002", "price_low": 24.5, "price_high": 30.0}]
    answer = (
        "It is $19.99; the median is $21.00; the other robot is $24.50 to $30.00; you said $20; "
        "a third is $7.25; and one is $99.99. Another is [number not verified]."
    )
    metrics = m.code_metrics(question, _turn(answer, citations=citations, calls=calls))
    assert metrics["price_classes"] == {
        "gold": 1,
        "computed": 1,
        "cited": 2,
        "shopper": 1,
        "uncited_record": 1,
        "unmatched": 1,
    }
    assert metrics["price_exact"] is False
    assert metrics["masks"] == 1
    assert metrics["gold_cited"] is False and metrics["gold_retrieved"] is True
    assert metrics["gold_price_stated"] is True


def test_gold_match_modes():
    assert m._match(["A", "B"], {"A"}, "all") is False
    assert m._match(["A", "B"], {"A"}, "any") is True
    assert m._match([], {"A"}, "none") is None


# --- the judge ----------------------------------------------------------------------------------


def test_parse_judge_reply_accepts_plain_fenced_and_wrapped_json():
    plain = json.dumps(GOOD_VERDICT)
    for text in (plain, f"```json\n{plain}\n```", f"Here is my grade:\n{plain}\nThanks."):
        verdict = m.parse_judge_reply(text)
        assert verdict["passed"] and verdict["reason_first"]
        assert verdict["unsupported_claims"] == []


def test_parse_judge_reply_normalizes_and_flags_key_order():
    data = {
        "relevance": " Partial ",
        "relevance_reason": "Misses the age.",
        "groundedness_reason": "One claim unsupported.",
        "unsupported_claims": ["  It is waterproof. ", ""],
        "groundedness": "FAIL",
        "correctness_reason": "Price right, age missing.",
        "correctness": "partial",
    }
    verdict = m.parse_judge_reply(json.dumps(data))
    assert verdict["relevance"] == "partial" and verdict["groundedness"] == "fail"
    assert verdict["unsupported_claims"] == ["It is waterproof."]
    assert verdict["reason_first"] is False and verdict["passed"] is False


@pytest.mark.parametrize(
    "text",
    [
        "",
        "no json here",
        "{not json",
        "[1, 2]",
        json.dumps({**GOOD_VERDICT, "relevance": "maybe"}),
        json.dumps({**GOOD_VERDICT, "correctness_reason": " "}),
        json.dumps({k: v for k, v in GOOD_VERDICT.items() if k != "groundedness"}),
        json.dumps({**GOOD_VERDICT, "unsupported_claims": "none"}),
    ],
)
def test_parse_judge_reply_rejects_unusable_replies(text):
    with pytest.raises(m.JudgeReplyError):
        m.parse_judge_reply(text)


def _judge_client(replies):
    llm = ScriptedLLM(replies)
    client = MeteredChatClient(
        llm,
        InMemoryLedger(),
        Meter("test"),
        who="lead-eval",
        purpose="e2e-judge",
        provider="openrouter",
        routing=m.judge_routing(make_settings(), m.JUDGE_MODEL),
        list_prices=m.JUDGE_LIST_PRICES,
    )
    return client, llm


def _judged_turn():
    return _turn(
        "It is $33.81 (2020 listing).",
        citations=[{"product_id": "B01MYTOKV8", "catalog": "project-2020", "title": "Helmet"}],
        calls=[{"name": "search", "arguments": {"text": "helmet"}, "output": '{"hits": [1]}'}],
    )


def test_judge_turn_sends_one_forced_json_call_with_sources_and_reference(catalogs):
    client, llm = _judge_client([ScriptedReply(content=json.dumps(GOOD_VERDICT))])
    question = _helmet_question(catalogs)
    result = m.judge_turn(question, _judged_turn(), client, model=m.JUDGE_MODEL, today=TODAY)
    assert result["failure"] is None and result["verdict"]["passed"]
    assert result["cost_usd"] > 0 and result["input_tokens"] == 10
    (request,) = llm.requests
    assert request["model"] == m.JUDGE_MODEL
    assert request["response_format"]["json_schema"]["strict"] is True
    schema = request["response_format"]["json_schema"]["schema"]
    assert list(schema["properties"]) == list(m._KEY_ORDER)  # each reason before its verdict
    assert request["extra_body"]["reasoning"]["effort"] == m.JUDGE_EFFORT
    provider = request["extra_body"]["provider"]
    assert provider["zdr"] is True and provider["require_parameters"] is True
    assert "quantizations" not in provider and "only" not in provider
    envelope = json.loads(request["messages"][1]["content"])
    assert envelope["answered_on"] == "2026-12-09"
    assert envelope["sources"] == [
        {"tool": "search", "arguments": {"text": "helmet"}, "output": {"hits": [1]}}
    ]
    assert envelope["reference"]["records"][0]["id"] == "B01MYTOKV8"
    assert request["messages"][0]["content"] == m.JUDGE_PROMPT


def test_an_unusable_judge_reply_is_a_judge_failure_not_a_verdict(catalogs):
    client, _ = _judge_client([ScriptedReply(content="I think it's fine.")])
    result = m.judge_turn(
        _helmet_question(catalogs), _judged_turn(), client, model=m.JUDGE_MODEL, today=TODAY
    )
    assert result["verdict"] is None and result["failure"].startswith("invalid_reply")
    assert result["raw"] == "I think it's fine."


def test_judge_envelope_leaves_out_sources_past_the_size_limit(catalogs, monkeypatch):
    monkeypatch.setattr(m, "SOURCES_MAX_CHARS", 30)
    turn = _turn(
        "x",
        calls=[
            {"name": "search", "arguments": {}, "output": '{"a": "' + "x" * 20 + '"}'},
            {"name": "get_products", "arguments": {}, "output": '{"b": "' + "y" * 20 + '"}'},
            {"name": "calculate", "arguments": {}, "output": None},
        ],
    )
    sources = json.loads(m.judge_envelope(_helmet_question(catalogs), turn, TODAY))["sources"]
    assert sources[0]["output"] == {"a": "x" * 20}
    assert sources[1]["output"].startswith("(output left out")
    assert sources[2]["output"] == "(output not captured)"


def test_judge_routing_keeps_the_agent_routing_for_the_agent_model():
    settings = make_settings()
    assert m.judge_routing(settings, settings.agent_model)["only"] == list(
        settings.openrouter_provider_order
    )
    other = m.judge_routing(settings, "anthropic/claude-haiku-5.5")
    assert other == {
        "zdr": True,
        "data_collection": "deny",
        "allow_fallbacks": True,
        "require_parameters": True,
    }


# --- scoring ------------------------------------------------------------------------------------


def test_summarize_counts_verdicts_and_metrics():
    def row(status, verdict=None, failure=None, **metrics):
        base = {"scored": True, "gold_cited": None, "gold_retrieved": None, "price_claims": 0}
        base |= {"price_exact": True, "gold_price_stated": None, "masks": 0, "tool_calls": 2}
        return {
            "kind": "facts_by_name",
            "status": status,
            "latency_s": 4.0,
            "cost_usd": 0.002,
            "metrics": base | metrics if status == "ok" else {"scored": False},
            "judge": {"verdict": verdict, "failure": failure, "cost_usd": 0.001},
        }

    passed = m.parse_judge_reply(json.dumps(GOOD_VERDICT))
    partial = {**passed, "correctness": "partial", "passed": False}
    rows = [
        row("ok", passed, gold_cited=True, price_claims=1),
        row("ok", partial, gold_cited=False, price_claims=2, price_exact=False, masks=1),
        row("ok", None, "invalid_reply (x)", gold_cited=True),
        row("error"),
        row("photo_missing"),
    ]
    s = m.summarize(rows)
    assert (s["rows"], s["answered"], s["errors"], s["skipped"]) == (5, 3, 1, 1)
    assert s["judged"] == 2 and s["judge_failures"] == 1 and s["passed"] == 1
    assert s["correctness"]["partial"] == 1 and s["relevance"]["pass"] == 2
    assert s["gold_cited"] == "2/3" and s["price_exact"] == "1/2" and s["masks"] == 1
    assert s["judge_cost"] == pytest.approx(0.005)


# --- the commands, offline ----------------------------------------------------------------------


def _args(**overrides):
    import argparse

    base = {
        "skip_check": True,
        "no_judge": False,
        "judge_model": m.JUDGE_MODEL,
        "judge_effort": m.JUDGE_EFFORT,
        "label": "test",
        "repeats": 1,
        "max_cost": 1.0,
        "only_failed": False,
    }
    return argparse.Namespace(**(base | overrides))


def test_run_writes_one_judged_row_per_question(catalogs, tmp_path, monkeypatch):
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("search", {"text": "Triple Eight helmet", "filters": {}})]),
            ScriptedReply(content="It is $33.81 (2020 listing).<sources>B01MYTOKV8</sources>"),
        ],
        settings=make_settings(openrouter_api_key="sk-test"),
    )
    capture = m.AgentCapture(kit.services.chat)
    services = replace(kit.services, chat=capture)
    judge, judge_llm = _judge_client([ScriptedReply(content=json.dumps(GOOD_VERDICT))])
    monkeypatch.setattr(m, "get_settings", lambda: kit.settings)
    monkeypatch.setattr(m, "_services", lambda settings: (services, capture, kit.ledger))
    monkeypatch.setattr(m, "make_judge_client", lambda settings, model, ledger: judge)
    out = tmp_path / "results.jsonl"
    m.run([_helmet_question(catalogs)], out, _args())
    (row,) = m.read_rows([out])
    assert row["qid"] == "h-helmet-price" and row["label"] == "test"
    assert row["retriever_kind"] == "fixture" and row["status"] == "ok"
    assert row["metrics"]["gold_cited"] and row["judge"]["verdict"]["passed"]
    assert row["gold"]["product_ids"] == ["B01MYTOKV8"]
    assert len(judge_llm.requests) == 1


def test_judge_command_regrades_stored_turns_into_a_new_file(tmp_path, monkeypatch, catalogs):
    question = _helmet_question(catalogs)
    graded = {
        "qid": "a",
        "kind": "price_good",
        "repeat": 1,
        "status": "ok",
        "at": "2026-12-09T10:00:00+00:00",
        **{k: question[k] for k in ("question", "photo", "gold")},
        **_judged_turn(),
        "judge": {"model": "old", "verdict": m.parse_judge_reply(json.dumps(GOOD_VERDICT))},
    }
    failed = {**graded, "qid": "b", "judge": {"model": "old", "verdict": None, "failure": "x"}}
    source = tmp_path / "in.jsonl"
    source.write_text("".join(json.dumps(r) + "\n" for r in (graded, failed)))
    client, llm = _judge_client([ScriptedReply(content=json.dumps(GOOD_VERDICT))])
    monkeypatch.setattr(m, "get_settings", lambda: make_settings(openrouter_api_key="sk-test"))
    monkeypatch.setattr(m, "make_judge_client", lambda settings, model, ledger: client)
    out = tmp_path / "out.jsonl"
    m.rejudge(source, out, _args(only_failed=True))
    first, second = m.read_rows([out])
    assert first["judge"]["model"] == "old" and "rejudged_from" not in first
    assert second["judge"]["verdict"]["passed"]
    assert second["rejudged_from"] == {"file": "in.jsonl", "model": "old"}
    assert json.loads(llm.requests[0]["messages"][1]["content"])["answered_on"] == "2026-12-09"


def test_select_filters_by_id_kind_and_needs(catalogs):
    project, extended = catalogs
    questions = m.build_questions(project, extended)
    assert [q["id"] for q in m.select(questions, only="absent-ps5")] == ["absent-ps5"]
    assert {q["kind"] for q in m.select(questions, kinds="not_carried")} == {"not_carried"}
    assert not any(
        "extended-2023" in q["needs"] for q in m.select(questions, skip_needs="extended-2023")
    )
    with pytest.raises(SystemExit):
        m.select(questions, only="nope")


# --- fix round 1: the ledger guard, masked prices, errored-turn cost ----------------------------


def _fake_build(kit, *, takes_ledger):
    seen = {}
    if takes_ledger:

        def build(settings, *, ledger=None):
            seen["ledger"] = ledger
            return replace(kit.services, ledger=ledger)

    else:

        def build(settings):
            return kit.services

    return build, seen


def test_services_hand_build_services_an_in_memory_ledger(monkeypatch):
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("search", {"text": "helmet", "filters": {}})]),
            ScriptedReply(content="It is $33.81 (2020 listing).<sources>B01MYTOKV8</sources>"),
        ]
    )
    build, seen = _fake_build(kit, takes_ledger=True)
    monkeypatch.setattr(m, "build_services", build)
    settings = make_settings(mongo_uri_project="mongodb://example.invalid/x")
    services, capture, ledger = m._services(settings)
    assert isinstance(seen["ledger"], InMemoryLedger) and ledger is seen["ledger"]
    assert services.ledger is ledger and services.chat is capture
    question = {"question": "helmet?", "photo": None}
    turn = m.run_question(question, services=services, settings=kit.settings, capture=capture)
    assert turn["status"] == "ok" and len(ledger.entries) == 2  # the turn's calls, in memory
    assert kit.ledger.entries == []


def test_services_refuse_without_the_ledger_keyword_when_a_mongo_uri_is_set(monkeypatch):
    kit = make_kit([])
    build, _ = _fake_build(kit, takes_ledger=False)
    monkeypatch.setattr(m, "build_services", build)
    for name in ("mongo_uri_project", "mongo_uri_extended"):
        with pytest.raises(m.LedgerUnsafe, match=r"needs build_services\(ledger=\.\.\.\)"):
            m._services(make_settings(**{name: "mongodb://example.invalid/x"}))
    services, _, ledger = m._services(make_settings())  # no URI: its own in-memory ledger
    assert ledger is kit.ledger and services.ledger is kit.ledger


def test_run_refuses_before_any_call_when_the_ledger_is_unsafe(monkeypatch, tmp_path):
    kit = make_kit([])
    build, _ = _fake_build(kit, takes_ledger=False)
    monkeypatch.setattr(m, "build_services", build)
    settings = make_settings(openrouter_api_key="sk-test", mongo_uri_project="mongodb://x.invalid")
    monkeypatch.setattr(m, "get_settings", lambda: settings)
    with pytest.raises(SystemExit, match="refusing to run: needs build_services"):
        m.run([], tmp_path / "out.jsonl", _args())
    assert not (tmp_path / "out.jsonl").exists()


def _price_question():
    return {
        "question": "How much is the helmet?",
        "gold": {
            "match": "any",
            "product_ids": ["B01MYTOKV8"],
            "asks_price": True,
            "records": [{"id": "B01MYTOKV8", "price": {"low": 33.81, "high": 33.81}}],
        },
    }


def test_a_masked_price_is_a_failed_figure():
    turn = _turn("It's $33.81, or [number not verified] in X-Large.")
    turn["trace"] = [{"type": "masked", "claims": ["$44.99"]}]
    metrics = m.code_metrics(_price_question(), turn)
    assert metrics["price_classes"] == {"masked": 1, "gold": 1}
    assert metrics["price_claims"] == 2 and metrics["price_exact"] is False
    assert metrics["masks"] == 1


def test_a_fully_masked_answer_stays_in_the_denominator():
    turn = _turn("The helmet is listed at [number not verified] (2020 listing).")
    turn["trace"] = [{"type": "masked", "claims": ["$33.80", "4.5"]}]  # 4.5 is not money
    metrics = m.code_metrics(_price_question(), turn)
    assert metrics["price_classes"] == {"masked": 1}
    assert metrics["price_exact"] is False and metrics["gold_price_stated"] is False
    row = {"kind": "facts_by_name", "status": "ok", "metrics": metrics, "judge": {}}
    assert m.summarize([row])["price_exact"] == "0/1"


def test_a_flagged_price_scores_as_a_masked_one_did():
    # Since F51 the answer keeps a failed figure, flagged; it still counts once, as failed.
    turn = _turn("It's $33.81, or <unverified>$44.99</unverified> in X-Large.")
    turn["trace"] = [{"type": "unverified", "claims": ["$44.99"]}]
    metrics = m.code_metrics(_price_question(), turn)
    assert metrics["price_classes"] == {"masked": 1, "gold": 1}
    assert metrics["price_claims"] == 2 and metrics["price_exact"] is False
    assert metrics["masks"] == 1 and metrics["gold_price_stated"] is True


def test_the_judge_reads_a_flagged_figure_with_its_warning(catalogs):
    turn = _turn("It is <unverified>$34.00</unverified> (2020 listing).")
    envelope = json.loads(m.judge_envelope(_helmet_question(catalogs), turn, TODAY))
    assert envelope["answer"] == "It is $34.00 [not verified] (2020 listing)."
    assert '"[not verified]"' in m.JUDGE_PROMPT and "a claim like any other" in m.JUDGE_PROMPT
    assert m._compact_trace([{"type": "unverified", "claims": ["$34.00"]}]) != []


def test_shopper_numbers_count_only_when_they_are_money():
    question = {**_price_question(), "question": "Is the Carrera 27606 Porsche 917K #26 cheap?"}
    metrics = m.code_metrics(question, _turn("It is $26.00."))
    assert metrics["price_classes"] == {"unmatched": 1}


def test_an_errored_turn_still_reports_what_it_spent(catalogs):
    kit = make_kit(  # the second model call has no reply: the turn ends in an error
        [ScriptedReply(tool_calls=[("search", {"text": "helmet", "filters": {}})])],
        settings=make_settings(openrouter_api_key="sk-test"),
    )
    capture = m.AgentCapture(kit.services.chat)
    services = replace(kit.services, chat=capture)
    turn = m.run_question(
        _helmet_question(catalogs), services=services, settings=kit.settings, capture=capture
    )
    assert turn["status"] == "error" and turn["answer"] is None
    assert turn["cost_usd"] > 0 and turn["cost_usd"] == pytest.approx(
        sum(e.cost_usd for e in kit.ledger.entries)
    )


def test_judge_records_sources_it_could_not_see(catalogs):
    client, _ = _judge_client([ScriptedReply(content=json.dumps(GOOD_VERDICT))])
    turn = _judged_turn()
    turn["tool_calls"].append({"name": "get_products", "arguments": {}, "output": None})
    result = m.judge_turn(
        _helmet_question(catalogs), turn, client, model=m.JUDGE_MODEL, today=TODAY
    )
    assert result["sources_omitted"] == 1
    row = {"qid": "q", "kind": "price_good", "status": "ok", "metrics": {}, "judge": result}
    assert m.summarize([row])["sources_incomplete"] == ["q"]


def test_rubric_covers_refusals_absence_and_not_carried():
    prompt = m.JUDGE_PROMPT
    assert "passes only when the sources show the store truly can't answer" in prompt
    assert "doesn't carry something is supported when the turn's searches" in prompt
    assert "without inventing what else the store holds, is relevant and correct" in prompt
    assert '"(output not captured)"' in prompt
