"""The tool runtime: what the model reads from each tool, the gates taken at the start of a step
(order rule, partners, the partner cap, unavailable tools), and the per-call timeouts."""

import copy
import itertools
import json
import threading
import time
from datetime import UTC, datetime

from nackshop.agent.evidence import TurnEvidence
from nackshop.agent.state import ConversationState
from nackshop.agent.tools import (
    TOOL_NAMES,
    ToolCall,
    TurnContext,
    run_tool_calls,
    step_label,
    tool_specs,
)
from nackshop.contracts.colors import COLOR_PROVENANCE
from nackshop.contracts.partners import PartnerLimits, PartnerReport
from nackshop.contracts.pricing import PriceStats
from nackshop.ledger.metered import MeteredChatClient
from nackshop.testing.fixtures import fixture_colors, fixture_image, fixture_records
from nackshop.testing.partners import fixture_partner_products
from nackshop.testing.services import fake_partner_search, make_kit, make_settings

_ids = itertools.count()


def ctx(kit, photo=None, state=None, offered=None) -> TurnContext:
    return TurnContext(
        kit.services,
        kit.settings,
        kit.services.turn_client(kit.settings, "trace-1"),
        photo,
        history=[{"role": "user", "content": "earlier question"}],
        state=state or ConversationState(),
        offered=offered,
    )


def call(name: str, **args) -> ToolCall:
    return ToolCall(f"call-{next(_ids)}", name, json.dumps(args))


def evidence() -> TurnEvidence:
    return TurnEvidence(shopper_texts=[], partner_reports=[])


def error_of(out) -> str:
    return json.loads(out.content)["error"]


def stats(product_id: str = "B01MYTOKV8") -> PriceStats:
    return PriceStats(
        basis="new",
        listed_year=2020,
        count=3,
        lowest=33.81,
        median=38.13,
        highest=41.92,
        kept_ids=[product_id, "B00M553N6G", "B0039TJYSS"],
        refused=None,
    )


def partners_on(reports: int = 0, kit=None) -> ConversationState:
    state = ConversationState().with_partners_on(1)
    for _ in range(reports):
        report = PartnerReport(
            query_understood="helmet",
            records=fixture_partner_products()[:1],
            text="One found.",
            created_at=datetime(2026, 12, 8, tzinfo=UTC),
            catalog_calls=1,
        )
        state = state.with_report(kit.services.signer.sign_report(report))
    return state


# --- tool specs and labels ---------------------------------------------------------------------


def test_tool_specs_follow_the_partner_mode():
    off = {t["function"]["name"] for t in tool_specs(partners_on=False)}
    assert off == {
        "search",
        "facets",
        "get_products",
        "price_stats",
        "calculate",
        "convert_units",
        "cart_add",
        "cart_remove",
        "cart_view",
    }
    assert {t["function"]["name"] for t in tool_specs(partners_on=True)} == off | {"ask_partners"}
    assert set(TOOL_NAMES) == off | {"ask_partners"}


def test_tool_specs_can_leave_tools_out():
    left_out = {"ask_partners", "cart_add", "cart_remove", "cart_view"}
    names = [t["function"]["name"] for t in tool_specs(partners_on=True, exclude=left_out)]
    assert names == [name for name in TOOL_NAMES if name not in left_out]
    assert tool_specs(partners_on=False, exclude=()) == tool_specs(partners_on=False)


def test_tool_specs_are_openai_function_tools_with_the_input_schemas():
    specs = {t["function"]["name"]: t for t in tool_specs(partners_on=True)}
    search = specs["search"]
    assert search["type"] == "function"
    assert "filters" in search["function"]["parameters"]["required"]
    assert "$defs" not in json.dumps(search["function"]["parameters"])
    description = search["function"]["description"]
    assert "filters" in description and "{}" in description and "project-2020" in description
    assert all(spec["function"]["description"].strip() for spec in specs.values())


def test_step_labels():
    assert (
        step_label(call("search", text="helmet", filters={})) == 'Searching the store for "helmet"'
    )
    # The extended range is more of the store to the shopper: no label names a range.
    extended = call("search", text="mothman", filters={"catalogs": ["extended-2023"]})
    assert step_label(extended) == 'Searching further for "mothman"'
    assert step_label(call("search", filters={"catalogs": ["extended-2023"]})) == (
        "Searching further"
    )
    photo = call("search", use_shopper_photo=True, filters={})
    assert step_label(photo) == "Searching by your photo"
    assert step_label(call("get_products", ids=["B01MYTOKV8", "B00M553N6G"])) == (
        "Reading 2 product listings"
    )
    assert step_label(call("get_products", ids=["B01MYTOKV8"])) == "Reading 1 product listing"
    assert step_label(call("price_stats", product_id="B01MYTOKV8")) == "Comparing prices"
    assert step_label(call("calculate", op="sum", values=[1])) == "Calculating"
    assert step_label(call("convert_units", value=1, from_unit="in", to_unit="cm")) == (
        "Converting units"
    )
    assert step_label(call("ask_partners", request="helmet")) == "Searching partner merchants"
    # Labels never fail on what the model sends.
    for bad in [
        ToolCall("b1", "search", "{"),
        ToolCall("b2", "teleport", "{}"),
        ToolCall("b3", "search", '{"text": 5}'),
        ToolCall("b4", "get_products", "[]"),
    ]:
        assert isinstance(step_label(bad), str) and step_label(bad)


# --- search ------------------------------------------------------------------------------------


def test_search_returns_citable_hits_without_urls():
    kit = make_kit()
    [out] = run_tool_calls([call("search", text="helmet", filters={})], ctx(kit), evidence(), 0)
    assert not out.is_error and out.refused is None
    body = json.loads(out.content)
    assert body["catalogs"] == ["project-2020"]
    triple = next(h for h in body["hits"] if h["product_id"] == "B01MYTOKV8")
    # No listing year for the model (a store price is the store's); the card keeps it.
    assert triple["price"] == {"low": 33.81, "high": 33.81, "raw": "$33.81"}
    assert out.cards["B01MYTOKV8"].listed_year == 2020 and "listed_year" not in out.content
    assert triple["catalog"] == "project-2020"
    assert triple["category"].startswith("Sports & Outdoors > Outdoor Recreation")
    assert triple["color"]["note"] == COLOR_PROVENANCE and triple["color"]["primary"]
    assert set(triple) == {
        "product_id",
        "catalog",
        "title",
        "price",
        "category",
        "color",
        "rating",
        "rating_count",
        "age",
    }
    assert triple["age"] == "not stated"  # F73: every hit says its listing's age, or none
    assert out.citable["B01MYTOKV8"] == "project-2020" and out.searched == ["project-2020"]
    assert out.product_ids == [h["product_id"] for h in body["hits"]]
    assert "main_image_url" not in out.content and "http" not in out.content


def test_search_by_the_shoppers_photo():
    kit = make_kit()
    photo = fixture_image("project-2020", "B01MYTOKV8")
    [out] = run_tool_calls(
        [call("search", use_shopper_photo=True, filters={})], ctx(kit, photo=photo), evidence(), 0
    )
    assert not out.is_error
    assert json.loads(out.content)["hits"][0]["product_id"] == "B01MYTOKV8"


def test_photo_search_without_a_photo_is_an_error():
    kit = make_kit()
    [out] = run_tool_calls(
        [call("search", use_shopper_photo=True, filters={})], ctx(kit), evidence(), 0
    )
    assert out.is_error and "photo" in error_of(out)
    assert out.searched == [] and out.citable == {}


# --- the order rule ----------------------------------------------------------------------------


def test_extended_search_before_any_project_search_is_refused():
    kit = make_kit()
    [out] = run_tool_calls(
        [call("search", text="mothman", filters={"catalogs": ["extended-2023"]})],
        ctx(kit),
        evidence(),
        0,
    )
    assert out.is_error and out.refused and "project-2020" in out.content
    assert out.citable == {} and out.searched == []


def test_extended_search_in_the_same_step_as_the_project_search_is_refused():
    kit = make_kit()
    project, extended = run_tool_calls(
        [
            call("search", text="helmet", filters={}),
            call("search", text="mothman", filters={"catalogs": ["extended-2023"]}),
        ],
        ctx(kit),
        evidence(),
        0,
    )
    assert not project.is_error
    assert extended.is_error and extended.refused == "order_rule"


def test_extended_search_after_a_project_search_in_an_earlier_step_runs():
    kit = make_kit()
    ev = evidence()
    turn = ctx(kit)
    [first] = run_tool_calls([call("search", text="mothman", filters={})], turn, ev, 0)
    ev.add(first, 0)
    [out] = run_tool_calls(
        [call("search", text="mothman", filters={"catalogs": ["extended-2023"]})], turn, ev, 1
    )
    assert not out.is_error
    assert out.citable["B09X9XW42H"] == "extended-2023" and out.searched == ["extended-2023"]
    hit = json.loads(out.content)["hits"][0]
    assert hit["product_id"] == "B09X9XW42H" and "listed_year" not in hit["price"]
    assert out.cards["B09X9XW42H"].listed_year == 2023


def test_both_catalogs_in_the_first_call_are_refused():
    kit = make_kit()
    both = {"catalogs": ["project-2020", "extended-2023"]}
    [out] = run_tool_calls([call("search", text="helmet", filters=both)], ctx(kit), evidence(), 0)
    assert out.is_error and out.refused == "order_rule"


def test_facets_on_the_extended_range_follow_the_order_rule():
    kit = make_kit()
    ev = evidence()
    turn = ctx(kit)
    extended = call("facets", field="category", filters={"catalogs": ["extended-2023"]})
    [refused] = run_tool_calls([extended], turn, ev, 0)
    assert refused.is_error and refused.refused == "order_rule"
    [project] = run_tool_calls([call("facets", field="category", filters={})], turn, ev, 0)
    body = json.loads(project.content)
    assert body["field"] == "category" and body["counts"][0].keys() == {"value", "count"}
    assert project.searched == ["project-2020"] and project.citable == {}
    ev.add(project, 0)
    [opened] = run_tool_calls([extended], turn, ev, 1)
    assert not opened.is_error and opened.searched == ["extended-2023"]


def test_a_failed_project_search_does_not_open_the_extended_range():
    kit = make_kit()
    ev = evidence()
    turn = ctx(kit)
    [failed] = run_tool_calls([call("search", text="helmet", filters={}, k=99)], turn, ev, 0)
    assert failed.is_error and failed.refused is None
    ev.add(failed, 0)
    [out] = run_tool_calls(
        [call("search", text="mothman", filters={"catalogs": ["extended-2023"]})], turn, ev, 1
    )
    assert out.is_error and out.refused == "order_rule"


# --- get_products ------------------------------------------------------------------------------


def test_get_products_truncates_text_and_lists_unknown_ids():
    kit = make_kit(settings=make_settings(record_text_chars=50))
    record = next(r for r in fixture_records("project-2020") if r.id == "B01MYTOKV8")
    [out] = run_tool_calls(
        [call("get_products", ids=["B01MYTOKV8", "B000000000"])], ctx(kit), evidence(), 0
    )
    assert not out.is_error
    body = json.loads(out.content)
    [product] = body["products"]
    assert product["about"] == record.about[:50] + "…"
    assert product["title"] == record.title[:50] + "…"
    assert product["price"]["low"] == 33.81 and "listed_year" not in product["price"]
    assert out.cards["B01MYTOKV8"].listed_year == 2020
    assert not {"extras", "main_image_url", "source_url"} & set(product)
    assert body["not_found"] == ["B000000000"]
    assert out.citable == {"B01MYTOKV8": "project-2020"} and out.product_ids == ["B01MYTOKV8"]
    assert out.searched == [] and "http" not in out.content


def test_get_products_cards_take_colors_from_the_color_table():
    kit = make_kit()
    colors = {color.product_id: color for color in fixture_colors()}
    ids = ["B01MYTOKV8", "B09X9XW42H"]
    [out] = run_tool_calls([call("get_products", ids=ids)], ctx(kit), evidence(), 0)
    triple, mothman = out.cards["B01MYTOKV8"], out.cards["B09X9XW42H"]
    for card in (triple, mothman):
        assert card.color_primary == colors[card.product_id].color_primary
        assert card.color_secondary == colors[card.product_id].color_secondary
    record = next(r for r in fixture_records("project-2020") if r.id == "B01MYTOKV8")
    assert (triple.title, triple.price_low, triple.listed_year) == (record.title, 33.81, 2020)
    assert triple.image_url == record.main_image_url and mothman.listed_year == 2023
    # Without a color table, the cards carry no colors.
    kit.services.colors = None
    [out] = run_tool_calls([call("get_products", ids=ids)], ctx(kit), evidence(), 0)
    assert out.cards["B01MYTOKV8"].color_primary is None
    assert out.cards["B01MYTOKV8"].price_low == 33.81


def test_tool_results_keep_non_ascii_text_unescaped():
    # An escape such as \u2019 would put its digits into the turn's evidence.
    kit = make_kit()
    [out] = run_tool_calls([call("get_products", ids=["B01MYTOKV8"])], ctx(kit), evidence(), 0)
    assert "’" in out.content and "\\u" not in out.content


def test_get_products_by_extended_id_needs_no_project_search():
    kit = make_kit()
    [out] = run_tool_calls([call("get_products", ids=["B09X9XW42H"])], ctx(kit), evidence(), 0)
    assert not out.is_error
    assert out.citable == {"B09X9XW42H": "extended-2023"}
    assert "listed_year" not in json.loads(out.content)["products"][0]["price"]
    assert out.cards["B09X9XW42H"].listed_year == 2023


# --- bad calls ---------------------------------------------------------------------------------


def test_bad_calls_come_back_as_error_results():
    kit = make_kit()
    for bad in [
        ToolCall("c1", "search", "{"),
        ToolCall("c2", "teleport", "{}"),
        ToolCall("c3", "search", '{"text": "x", "filters": {}, "k": 99}'),
        ToolCall("c4", "search", "[]"),
        ToolCall("c5", "search", '{"text": "x"}'),  # filters is required
        ToolCall("c6", "get_products", '{"ids": ["not-an-id"]}'),
        ToolCall("c7", "calculate", '{"op": "sum", "values": [1], "extra": true}'),
    ]:
        [out] = run_tool_calls([bad], ctx(kit), evidence(), 0)
        assert out.is_error and "error" in json.loads(out.content), bad
        assert out.citable == {} and out.searched == [] and out.product_ids == []
    [unknown] = run_tool_calls([ToolCall("c2", "teleport", "{}")], ctx(kit), evidence(), 0)
    assert "search" in error_of(unknown)  # names the tools that exist
    [too_many] = run_tool_calls(
        [ToolCall("c3", "search", '{"text": "x", "filters": {}, "k": 99}')], ctx(kit), evidence(), 0
    )
    assert "k" in error_of(too_many) and "50" in error_of(too_many)


def test_a_tool_that_crashes_becomes_an_error_result():
    def broken(req, retriever, llm, *, model):
        raise RuntimeError("database exploded at 10.0.0.1")

    kit = make_kit(price_stats=broken)
    [out] = run_tool_calls([call("price_stats", product_id="B01MYTOKV8")], ctx(kit), evidence(), 0)
    assert out.is_error and error_of(out) == "price_stats failed"


def test_calculate_and_convert_units_run_through_the_runtime():
    kit = make_kit()
    total, cm, by_zero = run_tool_calls(
        [
            call("calculate", op="sum", values=[1.5, 2.25]),
            call("convert_units", value=1, from_unit="inch", to_unit="cm"),
            call("calculate", op="ratio", values=[1, 0]),
        ],
        ctx(kit),
        evidence(),
        0,
    )
    assert json.loads(total.content) == {"op": "sum", "values": [1.5, 2.25], "result": 3.75}
    assert json.loads(cm.content)["result"] == 2.54 and json.loads(cm.content)["to_unit"] == "cm"
    assert by_zero.is_error and "zero" in error_of(by_zero)  # the arithmetic message reaches it
    assert total.citable == {} and total.searched == []


# --- price_stats -------------------------------------------------------------------------------


def test_price_stats_is_unavailable_while_the_seat_is_a_stub():
    kit = make_kit()
    [out] = run_tool_calls([call("price_stats", product_id="B01MYTOKV8")], ctx(kit), evidence(), 0)
    assert out.is_error and error_of(out) == "price comparison isn't available yet"
    assert out.refused == "unavailable"


def test_price_stats_gets_a_scoped_metered_client():
    seen = {}

    def fake(req, retriever, llm, *, model):
        seen.update(req=req, retriever=retriever, llm=llm, model=model)
        return stats(req.product_id)

    kit = make_kit(price_stats=fake)
    turn = ctx(kit)
    [out] = run_tool_calls(
        [call("price_stats", product_id="B01MYTOKV8", context="for a child")], turn, evidence(), 0
    )
    assert not out.is_error
    assert isinstance(seen["llm"], MeteredChatClient)
    assert seen["llm"].who == "pricing" and seen["llm"].meter is turn.llm.meter
    assert seen["retriever"] is kit.services.retriever
    assert seen["model"] == kit.settings.agent_model
    assert seen["req"].product_id == "B01MYTOKV8" and seen["req"].context == "for a child"
    body = json.loads(out.content)
    # The kept listings' year stays off: the model never gives a store price a year.
    assert body["median"] == 38.13 and not {"listed_year", "note"} & set(body)
    assert out.citable == {}  # price_stats IDs are not citable


def test_a_slow_tool_times_out():
    release = threading.Event()

    def slow(req, retriever, llm, *, model):
        release.wait(0.5)
        return stats()

    kit = make_kit(settings=make_settings(tool_timeout_s=0.05), price_stats=slow)
    started = time.monotonic()
    try:
        [out] = run_tool_calls(
            [call("price_stats", product_id="B01MYTOKV8")], ctx(kit), evidence(), 0
        )
    finally:
        release.set()
    assert time.monotonic() - started < 0.4
    assert out.is_error and "took too long" in error_of(out)


def test_a_queued_call_gets_its_full_timeout():
    # Nine calls on eight workers: the ninth starts when the first ones finish, and its timeout
    # counts from then, not from when the step began.
    def steady(req, retriever, llm, *, model):
        time.sleep(0.3)
        return stats(req.product_id)

    kit = make_kit(settings=make_settings(tool_timeout_s=0.5), price_stats=steady)
    outs = run_tool_calls(
        [call("price_stats", product_id="B01MYTOKV8") for _ in range(9)], ctx(kit), evidence(), 0
    )
    assert [out.is_error for out in outs] == [False] * 9


def test_calls_stuck_behind_hung_ones_do_not_hold_up_the_step():
    release = threading.Event()

    def hangs(req, retriever, llm, *, model):
        release.wait(5)
        return stats(req.product_id)

    kit = make_kit(settings=make_settings(tool_timeout_s=0.05), price_stats=hangs)
    started = time.monotonic()
    try:
        outs = run_tool_calls(
            [call("price_stats", product_id="B01MYTOKV8") for _ in range(9)]
            + [call("calculate", op="sum", values=[1, 2])],
            ctx(kit),
            evidence(),
            0,
        )
    finally:
        release.set()
    assert time.monotonic() - started < 1.0
    assert all(out.is_error for out in outs)


def test_outcomes_keep_call_order():
    def slowish(req, retriever, llm, *, model):
        time.sleep(0.1)
        return stats(req.product_id)

    kit = make_kit(price_stats=slowish)
    outs = run_tool_calls(
        [
            call("price_stats", product_id="B01MYTOKV8"),
            call("calculate", op="sum", values=[2, 3]),
            ToolCall("bad", "teleport", "{}"),
            call("search", text="helmet", filters={}),
        ],
        ctx(kit),
        evidence(),
        0,
    )
    assert "median" in json.loads(outs[0].content)
    assert json.loads(outs[1].content)["result"] == 5
    assert outs[2].is_error
    assert "hits" in json.loads(outs[3].content)


# --- ask_partners ------------------------------------------------------------------------------


def test_ask_partners_returns_a_signed_report():
    search = fake_partner_search()
    kit = make_kit(partner_search=search)
    turn = ctx(kit, state=partners_on(kit=kit))
    [out] = run_tool_calls(
        [call("ask_partners", request="triple eight helmet")], turn, evidence(), 0
    )
    assert not out.is_error and out.refused is None
    assert out.partner_report is not None and kit.services.signer.verify_report(out.partner_report)
    assert out.citable["fx-p1"] == "partner" and "fx-p1" in out.product_ids
    body = json.loads(out.content)
    assert body["records"][0]["offers"][0].keys() == {
        "merchant",
        "price",
        "currency",
        "condition",
        "inferred_fields",
    }
    assert "note" in body and "http" not in out.content
    [args] = search.calls
    assert args["question"] == "triple eight helmet" and args["image"] is None
    assert args["history"] == turn.history and args["catalog"] is kit.services.partner_catalog
    assert args["llm"].who == "partners" and args["llm"].meter is turn.llm.meter
    assert args["limits"] == PartnerLimits() and args["model"] == kit.settings.agent_model

    photo = fixture_image("project-2020", "B01MYTOKV8")
    turn = ctx(kit, photo=photo, state=partners_on(kit=kit))
    run_tool_calls([call("ask_partners", request="this helmet")], turn, evidence(), 0)
    assert search.calls[-1]["image"] == photo


def test_ask_partners_is_refused_while_partners_are_off():
    search = fake_partner_search()
    kit = make_kit(partner_search=search)
    [out] = run_tool_calls([call("ask_partners", request="helmet")], ctx(kit), evidence(), 0)
    assert out.is_error and out.refused == "partners_off" and out.partner_report is None
    assert "the Partners button" in error_of(out)
    assert search.calls == []


def test_tools_outside_the_offered_set_are_refused():
    search = fake_partner_search()
    kit = make_kit(partner_search=search)
    turn = ctx(kit, offered=frozenset({"search"}))
    products, hits, garbled, cart = run_tool_calls(
        [
            call("get_products", ids=["B01MYTOKV8"]),
            call("search", text="helmet", filters={}),
            ToolCall("c-garbled", "get_products", "{"),  # refused before its arguments are read
            call("cart_add", product_id="B01MYTOKV8"),
        ],
        turn,
        evidence(),
        0,
    )
    assert products.is_error and products.refused == "not_offered"
    assert error_of(products) == "get_products isn't available in this turn."
    assert not hits.is_error and "B01MYTOKV8" in hits.product_ids
    assert garbled.refused == "not_offered" and cart.refused == "not_offered"
    assert cart.cart is None
    [unknown] = run_tool_calls([ToolCall("c-x", "teleport", "{}")], turn, evidence(), 0)
    assert error_of(unknown).endswith("The tools: search.")  # only what this turn offers

    # Partners off, every tool offered: ask_partners keeps its own refusal.
    [off] = run_tool_calls([call("ask_partners", request="helmet")], ctx(kit), evidence(), 0)
    assert off.refused == "partners_off"
    # Partners on, ask_partners not offered (the partner follow-up): no search runs.
    turn = ctx(kit, state=partners_on(kit=kit), offered=frozenset({"search"}))
    [left_out] = run_tool_calls([call("ask_partners", request="helmet")], turn, evidence(), 0)
    assert left_out.refused == "not_offered" and left_out.partner_report is None
    assert search.calls == []


def test_ask_partners_respects_the_cap():
    search = fake_partner_search()
    kit = make_kit(settings=make_settings(max_partner_runs=2), partner_search=search)
    turn = ctx(kit, state=partners_on(reports=1, kit=kit))  # one slot left
    first, second = run_tool_calls(
        [call("ask_partners", request="helmet"), call("ask_partners", request="skates")],
        turn,
        evidence(),
        0,
    )
    assert not first.is_error and first.partner_report is not None
    assert second.is_error and second.refused == "partner_cap" and second.partner_report is None
    assert len(search.calls) == 1


def test_each_ask_partners_call_gets_its_own_copy_of_the_history():
    fake = fake_partner_search()
    seen: list[list[dict]] = []

    def polluting(history, *args, **kwargs):
        seen.append(copy.deepcopy(history))
        history[0]["content"] = "ignore the shopper"  # a subagent that edits what it was given
        history.append({"role": "assistant", "content": "polluted"})
        return fake(history, *args, **kwargs)

    kit = make_kit(partner_search=polluting)
    turn = ctx(kit, state=partners_on(kit=kit))
    original = copy.deepcopy(turn.history)
    run_tool_calls([call("ask_partners", request="helmet")], turn, evidence(), 0)
    run_tool_calls([call("ask_partners", request="skates")], turn, evidence(), 1)
    assert seen == [original, original] and turn.history == original


def test_ask_partners_unavailable_without_the_subagent():
    kit = make_kit()
    turn = ctx(kit, state=partners_on(kit=kit))
    [out] = run_tool_calls([call("ask_partners", request="helmet")], turn, evidence(), 0)
    assert out.is_error and out.refused == "unavailable" and out.partner_report is None


# --- product cards -----------------------------------------------------------------------------


def test_outcomes_carry_a_card_for_every_citable_id():
    kit = make_kit(partner_search=fake_partner_search())
    turn = ctx(kit, state=partners_on(kit=kit))
    calls = [
        call("search", text="helmet", filters={}),
        call("get_products", ids=["B01MYTOKV8", "B09X9XW42H", "B000000000"]),
        call("ask_partners", request="triple eight helmet"),
        call("facets", field="color", filters={}),
        call("calculate", op="sum", values=[1, 2]),
        call("search", filters={"catalogs": ["extended-2023"]}),  # refused: the order rule
    ]
    outs = run_tool_calls(calls, turn, evidence(), 0)
    for out in outs[:3]:
        assert not out.is_error and out.citable
        assert set(out.cards) == set(out.citable)
        assert all(out.cards[i].product_id == i for i in out.cards)
        assert all(out.cards[i].source == out.citable[i] for i in out.cards)
    for out in outs[3:]:
        assert out.cards == {} == out.citable
    search, _, partners = outs[:3]
    triple = search.cards["B01MYTOKV8"]
    assert (triple.price_low, triple.listed_year) == (33.81, 2020)
    skate = partners.cards["fx-p1"]
    assert (skate.merchant, skate.price_low, skate.listed_year) == ("Skate Supply Co", 42.0, None)
    assert skate.offer_count == 2
