"""The tool runtime's F33/F37/F44 duties: price_stats runs on the tool budget, a calculation over
an approximate figure is approximate itself, and a store tool that can't run (a catalog that isn't
live, no answer from Voyage) says so, with its query embeddings on the turn's meter."""

import json
import time
from decimal import Decimal
from types import SimpleNamespace

import pytest

from nackshop.agent.atlas import (
    EXTENDED_UNAVAILABLE,
    VOYAGE_UNAVAILABLE,
    CatalogGuard,
    MeteredVoyageClient,
    VoyageUnavailable,
)
from nackshop.agent.checks import number_claims
from nackshop.agent.evidence import TurnEvidence
from nackshop.agent.state import ConversationState
from nackshop.agent.tools import APPROXIMATE_RESULT_NOTE, ToolCall, TurnContext, run_tool_calls
from nackshop.contracts.pricing import PriceStats
from nackshop.contracts.retrieval import SearchRequest
from nackshop.testing.services import make_kit, make_settings


def ctx(kit) -> TurnContext:
    return TurnContext(
        kit.services,
        kit.settings,
        kit.services.turn_client(kit.settings, "trace-1"),
        None,
        history=[],
        state=ConversationState(),
    )


def call(name: str, **args) -> ToolCall:
    return ToolCall("call-1", name, json.dumps(args))


def test_price_stats_gets_a_client_carrying_the_tool_budget():
    seen = {}

    def fake(req, retriever, llm, *, model):
        seen["remaining"] = llm.remaining_s()
        return PriceStats(
            basis="new",
            listed_year=2020,
            count=0,
            lowest=None,
            median=None,
            highest=None,
            kept_ids=[],
            refused="Couldn't compare prices right now.",
        )

    kit = make_kit(settings=make_settings(tool_timeout_s=15.0), price_stats=fake)
    turn = ctx(kit)
    started = time.monotonic()
    [out] = run_tool_calls(
        [call("price_stats", product_id="B01MYTOKV8")],
        turn,
        TurnEvidence(shopper_texts=[], partner_reports=[]),
        0,
    )
    assert not out.is_error
    assert 14.0 < seen["remaining"] <= 15.0 + (time.monotonic() - started)
    assert turn.llm.remaining_s() is None  # the turn's own client is unchanged


def calculated(evidence, *values, op="sum"):
    [out] = run_tool_calls(
        [call("calculate", op=op, values=list(values))], ctx(make_kit()), evidence, 0
    )
    assert not out.is_error
    return out


def test_a_calculation_over_an_approximate_figure_is_approximate():
    evidence = TurnEvidence(shopper_texts=[], partner_reports=[])
    evidence.pool.add_approximate([Decimal("33.33")])
    evidence.pool.add_text("5.00")
    over_approx, exact = calculated(evidence, 33.33, 5), calculated(evidence, 5, 5)
    assert over_approx.numbers == "approximate"
    assert json.loads(over_approx.content)["note"] == APPROXIMATE_RESULT_NOTE
    assert exact.numbers == "exact" and "note" not in json.loads(exact.content)


@pytest.mark.parametrize(
    ("values", "op"),
    [
        ([30, 1.111], "product"),  # the model converting a currency itself
        ([33.3, 0], "sum"),  # a converted figure, rounded
        ([99.99], "sum"),  # plain laundering
    ],
)
def test_a_calculation_over_an_unsupported_input_adds_no_evidence(values, op):
    evidence = TurnEvidence(shopper_texts=["Is EUR 30.00 a good price?"], partner_reports=[])
    evidence.pool.add_approximate([Decimal("33.33")])
    out = calculated(evidence, *values, op=op)
    assert out.numbers == "none"
    body = json.loads(out.content)
    assert set(body) == {"op", "values", "result"}  # the tool still answers, unchanged
    [claim] = number_claims(f"${Decimal(repr(body['result'])):.2f}")
    approximately_before = evidence.pool.supports_approximately(claim)
    evidence.add(out, 1)
    assert not evidence.pool.supports(claim)
    assert evidence.pool.supports_approximately(claim) == approximately_before
    for value in values:  # its inputs don't become evidence either
        assert evidence.pool.classify(Decimal(repr(value))) != "exact" or value in (0, 30)


def test_a_calculation_over_prices_fetched_in_the_same_step_is_exact():
    from nackshop.testing.services import make_kit as kit_with

    kit = kit_with()
    evidence = TurnEvidence(shopper_texts=[], partner_reports=[])
    search, total = run_tool_calls(
        [
            ToolCall("c1", "search", json.dumps({"text": "skateboard helmet", "filters": {}})),
            ToolCall("c2", "calculate", json.dumps({"op": "sum", "values": [33.81, 38.13]})),
        ],
        ctx(kit),
        evidence,
        0,
    )
    assert not search.is_error and total.numbers == "exact"


def test_legitimate_calculations_stay_exact():
    store = '{"hits":[{"product_id":"B01MYTOKV8","price":{"low":33.81}}]}'
    for shopper, values in [
        ("make it two", [2, 33.81]),  # a quantity in words
        ("I need 3 of them", [3, 33.81]),  # a count the shopper typed
        ("a dozen please", [12, 33.81]),
    ]:
        evidence = TurnEvidence(shopper_texts=[shopper], partner_reports=[])
        evidence.add(outcome_of(store), 0)
        assert calculated(evidence, *values, op="product").numbers == "exact", shopper
    evidence = TurnEvidence(shopper_texts=[], partner_reports=[partner_report()])
    assert calculated(evidence, 42.0, 39.95).numbers == "exact"  # partner offers


def outcome_of(content: str):
    from nackshop.agent.tools import ToolOutcome

    return ToolOutcome(content, False, "", [], {}, [])


def partner_report():
    from datetime import UTC, datetime

    from nackshop.contracts.partners import PartnerReport
    from nackshop.testing.partners import fixture_partner_products

    return PartnerReport(
        query_understood="helmet",
        records=fixture_partner_products()[:2],  # $42.00 and $39.95 among the offers
        text="Two found.",
        created_at=datetime(2026, 12, 8, tzinfo=UTC),
        catalog_calls=1,
    )


def test_a_partner_search_gets_a_client_bounded_by_its_own_timeout():
    from nackshop.contracts.partners import PartnerLimits
    from nackshop.testing.services import fake_partner_search

    fake = fake_partner_search()
    kit = make_kit(partner_search=fake)
    turn = ctx(kit)
    turn.state = ConversationState().with_partners_on(1)
    [out] = run_tool_calls(
        [call("ask_partners", request="helmet")],
        turn,
        TurnEvidence(shopper_texts=[], partner_reports=[]),
        0,
    )
    assert not out.is_error
    remaining = fake.calls[0]["llm"].remaining_s()
    assert PartnerLimits().timeout_s - 2 < remaining <= PartnerLimits().timeout_s


def _search(catalogs: list[str]) -> ToolCall:
    return call("search", text="bike helmet", filters={"catalogs": catalogs})


def test_an_extended_range_that_isnt_live_is_a_clear_tool_error():
    kit = make_kit()
    kit.services.retriever = CatalogGuard(kit.services.retriever, ["project-2020"])
    turn, evidence = ctx(kit), TurnEvidence(shopper_texts=[], partner_reports=[])
    [project] = run_tool_calls([_search(["project-2020"])], turn, evidence, 0)
    assert not project.is_error and project.product_ids
    evidence.add(project, 0)  # the order rule lets the extended range follow
    for catalogs in (["extended-2023"], ["project-2020", "extended-2023"]):
        [out] = run_tool_calls([_search(catalogs)], turn, evidence, 1)
        assert out.is_error and json.loads(out.content) == {"error": EXTENDED_UNAVAILABLE}
        assert out.refused is None and out.citable == {}


def run_recording_searches(*calls: ToolCall, step: int = 1):
    """The calls run as one step after a project-2020 search (the order rule lets the extended
    range follow); the outcomes, and the filters' catalogs of each search request the retriever
    saw (the first search's own is left out)."""
    kit = make_kit()
    seen: list[list[str]] = []
    inner = kit.services.retriever

    class Recorder:
        def search(self, request):
            seen.append(list(request.filters.catalogs))
            return inner.search(request)

    kit.services.retriever = Recorder()
    turn, evidence = ctx(kit), TurnEvidence(shopper_texts=[], partner_reports=[])
    [first] = run_tool_calls([_search(["project-2020"])], turn, evidence, 0)
    evidence.add(first, 0)
    seen.clear()
    return run_tool_calls(list(calls), turn, evidence, step), seen


@pytest.mark.parametrize("catalogs", ['["extended-2023"]', ["extended-2023"]])
def test_search_top_level_catalogs_moves_into_filters(catalogs):
    misplaced = call("search", text="laptop", catalogs=catalogs, filters={})
    [out], seen = run_recording_searches(misplaced)
    assert not out.is_error, out.content
    assert seen == [["extended-2023"]]


def test_search_top_level_catalogs_never_overrides_filters():
    misplaced = call(
        "search",
        text="laptop",
        catalogs='["extended-2023"]',
        filters={"catalogs": ["project-2020"]},
    )
    [out], seen = run_recording_searches(misplaced)
    assert not out.is_error, out.content
    assert seen == [["project-2020"]]


@pytest.mark.parametrize("catalogs", ["[]", []])
def test_search_top_level_empty_catalogs_dropped(catalogs):
    misplaced = call("search", text="laptop", catalogs=catalogs, filters={})
    [out], seen = run_recording_searches(misplaced)
    assert not out.is_error, out.content
    assert seen == [["project-2020"]]  # the filters' default


@pytest.mark.parametrize("catalogs", ["extended", '"extended-2023"', 3])
def test_search_unparseable_top_level_catalogs_is_still_an_invalid_call(catalogs):
    misplaced = call("search", text="laptop", catalogs=catalogs, filters={})
    [out], seen = run_recording_searches(misplaced)
    assert out.is_error and "Invalid arguments for search" in out.content
    assert "catalogs" in out.content and seen == []


def test_facets_top_level_catalogs_moves_into_filters():
    from nackshop.agent.tools import forgive_misplaced_catalogs

    args = {"field": "brand", "catalogs": '["extended-2023"]', "filters": {"max_price": 50}}
    assert forgive_misplaced_catalogs("facets", args) == {
        "field": "brand",
        "filters": {"max_price": 50, "catalogs": ["extended-2023"]},
    }
    assert "catalogs" in args  # the model's own arguments are not changed
    other = {"ids": ["B000000000"], "catalogs": ["extended-2023"]}
    assert forgive_misplaced_catalogs("get_products", other) is other


def test_a_query_embedding_goes_on_the_turns_meter_within_the_tool_budget():
    """The search job runs inside a tool scope: the turn's meter and the tool's deadline."""
    timeouts: list[float] = []

    class Voyage:
        def multimodal_embed(self, **kwargs):
            return SimpleNamespace(embeddings=[[0.1]], text_tokens=4, image_pixels=0)

    def connect(timeout_s):
        timeouts.append(timeout_s)
        return Voyage()

    kit = make_kit(settings=make_settings(tool_timeout_s=3.0))
    voyage = MeteredVoyageClient(connect, kit.ledger, timeout_s=5.0, retries=1)

    class EmbeddingRetriever:
        def search(self, request):
            voyage.multimodal_embed(inputs=[[request.text]], model="m", input_type="query")
            return []

    kit.services.retriever = EmbeddingRetriever()
    turn = ctx(kit)
    [out] = run_tool_calls(
        [_search(["project-2020"])], turn, TurnEvidence(shopper_texts=[], partner_reports=[]), 0
    )
    assert not out.is_error
    [entry] = turn.llm.meter.entries
    assert (entry.provider, entry.trace_id, entry.input_tokens) == ("voyage", "trace-1", 4)
    assert kit.ledger.entries == [entry]
    assert 0 < timeouts[0] <= 3.0  # what was left of the 3 s tool budget, not the 5 s default


def test_no_answer_from_voyage_is_a_clear_tool_error():
    class SilentRetriever:
        def search(self, request):
            raise VoyageUnavailable(VOYAGE_UNAVAILABLE)

    kit = make_kit()
    kit.services.retriever = SilentRetriever()
    [out] = run_tool_calls(
        [_search(["project-2020"])], ctx(kit), TurnEvidence(shopper_texts=[], partner_reports=[]), 0
    )
    assert out.is_error and json.loads(out.content) == {"error": VOYAGE_UNAVAILABLE}


# --- the model number in `get_products` --------------------------------------------------------


def read_product(monkeypatch, extras: dict) -> dict:
    """`get_products` on B01MYTOKV8, its record carrying `extras`; as the model sees it."""
    kit = make_kit()
    real = kit.services.retriever.get_products
    monkeypatch.setattr(
        kit.services.retriever,
        "get_products",
        lambda ids: [r.model_copy(update={"extras": extras}) for r in real(ids)],
    )
    [out] = run_tool_calls(
        [call("get_products", ids=["B01MYTOKV8"])],
        ctx(kit),
        TurnEvidence(shopper_texts=[], partner_reports=[]),
        0,
    )
    assert not out.is_error
    [product] = json.loads(out.content)["products"]
    return product


def test_get_products_shows_the_model_number_and_no_other_extra(monkeypatch):
    product = read_product(
        monkeypatch, {"model_number": "PTC106", "age_raw": "3+ years", "subtitle": "x"}
    )
    assert product["model_number"] == "PTC106"
    assert "extras" not in product and "age_raw" not in product and "subtitle" not in product


@pytest.mark.parametrize("extras", [{}, {"age_raw": "3+ years"}, {"model_number": ""}])
def test_get_products_omits_the_model_number_when_there_is_none(monkeypatch, extras):
    product = read_product(monkeypatch, extras)
    assert "model_number" not in product and "extras" not in product


def test_get_products_description_names_the_model_number():
    from nackshop.agent.tools import GET_PRODUCTS_DESCRIPTION

    assert "model_number" in GET_PRODUCTS_DESCRIPTION


# --- an age filter keeps listings that state no age (F23 amended, F73) ----------------------------


def searched(kit, photo: bytes | None = None, **args):
    """One `search` call through the runtime, inside its tool scope, as the model sends it."""
    turn = ctx(kit)
    turn.photo = photo
    [out] = run_tool_calls(
        [call("search", **args)], turn, TurnEvidence(shopper_texts=[], partner_reports=[]), 0
    )
    assert not out.is_error, out.content
    return out


def test_an_age_filtered_search_keeps_listings_that_state_no_age_and_says_so():
    from nackshop.agent.tools import AGE_NOT_STATED

    out = searched(make_kit(), text="toys games", filters={"age_months": 24}, k=50)
    hits = {hit["product_id"]: hit for hit in json.loads(out.content)["hits"]}
    assert hits["B076QM9P5W"]["age"] == AGE_NOT_STATED == "not stated"  # no age: kept, and said
    assert hits["B00TV3NLVW"]["age"] == {"min_months": 0, "max_months": None, "raw": "0monthsandup"}
    assert "B07DD1KVVY" not in hits  # 3-10 months: a stated age that doesn't hold 24
    # Without an age filter, every hit still says its listing's age, so the model never guesses
    # that a listing states none (a live answer did, of a 3-to-7-year listing).
    plain = json.loads(searched(make_kit(), text="toys games", filters={}, k=50).content)
    ages = {hit["product_id"]: hit["age"] for hit in plain["hits"]}
    assert ages["B07DD1KVVY"]["raw"] == "3-10months" and ages["B076QM9P5W"] == "not stated"


# --- an empty filtered search is widened once (F74) ---------------------------------------------


def test_an_empty_filtered_search_comes_back_with_the_widened_hits_labelled():
    from nackshop.agent.tools import result_cards

    # Every puzzle in the project catalog states an age of 8 years and up: none holds 12 months.
    out = searched(make_kit(), text="puzzle", filters={"age_months": 12})
    body = json.loads(out.content)
    assert body["catalogs"] == ["project-2020"] and body["hits"] == []  # its own result, empty
    widened = body["widened"]
    assert widened["dropped"] == ["age_months"]
    assert widened["note"].startswith(
        "No products matched all your filters. Without the age filter, these matched."
    )
    assert "never present it as meeting it" in widened["note"]
    ids = [hit["product_id"] for hit in widened["hits"]]
    assert set(ids) == {"B075DQVM4X", "B07FSJWS69", "B00LM75AOG"}
    assert all(isinstance(hit["age"], dict) for hit in widened["hits"])  # each one's own age
    # The shopper sees the step; the widened products are the result's, with their cards.
    assert out.summary == "Searched again without the age filter: 3 products found"
    assert out.product_ids == ids and set(out.citable) == set(ids)
    assert [card.product_id for card in result_cards("search", out)] == ids
    assert out.searched == ["project-2020"]


def test_the_widened_hits_get_thumbnails_like_any_search_hit():
    from nackshop.agent.photos import TurnPhotos

    out = searched(make_kit(), text="puzzle", filters={"age_months": 12})
    plan, unsent = TurnPhotos(make_settings()).plan([("search", out)])
    assert [request.product_id for request in plan] == out.product_ids
    assert {request.size for request in plan} == {"thumb"} and unsent == []


class RuleRetriever:
    """A retriever that finds one product only when `rule(filters)` holds; it records every
    request it gets (from several threads)."""

    def __init__(self, rule, delay_s: float = 0.0):
        from nackshop.testing.services import fixture_retriever

        self.rule = rule
        self.delay_s = delay_s
        self.requests: list = []
        self.hit = fixture_retriever().search(SearchRequest(text="skateboard helmet"))[0]

    def search(self, request):
        self.requests.append(request)
        if self.delay_s and len(self.requests) > 1:
            time.sleep(self.delay_s)
        return [self.hit] if self.rule(request.filters) else []


ALL_FILTERS = {
    "catalogs": ["project-2020"],
    "category_prefix": ["Toys & Games"],
    "price_max": 20,
    "colors": ["red"],
    "age_months": 24,
    "min_rating": 4.0,
}


def widened_by(rule, **filters):
    kit = make_kit()
    kit.services.retriever = retriever = RuleRetriever(rule)
    out = searched(kit, text="helmet", filters=filters or ALL_FILTERS)
    return json.loads(out.content), out, retriever


def test_widening_drops_the_weakest_filter_that_brings_products_back():
    # Dropping the rating or the category would each bring the product back: the rating goes.
    body, out, retriever = widened_by(lambda f: f.min_rating is None or f.category_prefix is None)
    assert body["widened"]["dropped"] == ["min_rating"]
    assert out.summary == "Searched again without the rating filter: 1 product found"
    # The search, then each single drop, in parallel; no pair, and `catalogs` never changes.
    assert len(retriever.requests) == 1 + 5
    assert all(r.filters.catalogs == ALL_FILTERS["catalogs"] for r in retriever.requests)
    assert all(r.text == "helmet" for r in retriever.requests)


@pytest.mark.parametrize(
    ("rule", "dropped"),
    [
        (lambda f: f.colors == [], ["colors"]),
        (lambda f: f.age_months is None, ["age_months"]),
        (lambda f: f.price_max is None, ["price_max"]),
        (lambda f: f.category_prefix is None, ["category_prefix"]),
    ],
)
def test_each_filter_can_be_the_one_dropped(rule, dropped):
    body, _, _ = widened_by(rule)
    assert body["widened"]["dropped"] == dropped


def test_the_price_bounds_are_one_filter():
    body, _, retriever = widened_by(
        lambda f: f.price_min is None and f.price_max is None, price_min=5, price_max=6
    )
    assert body["widened"]["dropped"] == ["price_min", "price_max"]
    assert len(retriever.requests) == 2  # one filter, so one drop


def test_pairs_are_tried_only_when_every_single_drop_is_empty_keeping_the_stronger_filters():
    # Only two filters gone at once bring it back: color and age, or rating and category. The
    # pair that keeps the category (the strongest) wins.
    body, out, retriever = widened_by(
        lambda f: (
            (f.colors == [] and f.age_months is None)
            or (f.min_rating is None and f.category_prefix is None)
        )
    )
    assert body["widened"]["dropped"] == ["colors", "age_months"]
    assert "Without the color and age filters, these matched." in body["widened"]["note"]
    assert out.summary == "Searched again without the color and age filters: 1 product found"
    assert len(retriever.requests) == 1 + 5 + 10  # the search, five singles, ten pairs


def test_widen_drops_orders_singles_and_pairs_weakest_first():
    from nackshop.agent.tools import WIDEN_ORDER, widen_drops

    assert WIDEN_ORDER == ("rating", "color", "age", "price", "category")
    assert widen_drops(["category", "age", "rating"], 1) == [("rating",), ("age",), ("category",)]
    assert widen_drops(list(WIDEN_ORDER), 2)[:4] == [
        ("rating", "color"),
        ("rating", "age"),
        ("color", "age"),
        ("rating", "price"),
    ]
    assert widen_drops(list(WIDEN_ORDER), 2)[-1] == ("price", "category")
    assert widen_drops(["age"], 2) == []


def test_a_search_with_nothing_to_drop_is_not_widened():
    body, out, retriever = widened_by(lambda f: False, catalogs=["project-2020"])
    assert body == {"catalogs": ["project-2020"], "hits": []}
    assert out.summary == "No products found" and len(retriever.requests) == 1


def test_when_every_widened_try_is_empty_too_the_result_says_so():
    body, out, retriever = widened_by(lambda f: False)
    assert body["hits"] == [] and "widened" not in body
    assert body["note"] == (
        "No products matched, even when the store searched again without any one or two of the "
        "filters."
    )
    assert out.summary == "No products found, even with fewer filters"
    assert out.product_ids == [] and len(retriever.requests) == 16
    one = widened_by(lambda f: False, price_max=10)[0]
    assert one["note"].endswith("searched again without the price filter.")


def test_a_failed_widened_try_counts_as_empty():
    class Flaky(RuleRetriever):
        def search(self, request):
            if request.filters.min_rating is None:
                self.requests.append(request)
                raise RuntimeError("boom")
            return super().search(request)

    kit = make_kit()
    kit.services.retriever = Flaky(lambda f: f.colors == [])
    body = json.loads(searched(kit, text="helmet", filters=ALL_FILTERS).content)
    assert body["widened"]["dropped"] == ["colors"]


class FailingRetries(RuleRetriever):
    """The shopper's own search runs and finds nothing; every widened try raises."""

    def search(self, request):
        if self.requests:
            self.requests.append(request)
            raise RuntimeError("atlas timed out")
        return super().search(request)


@pytest.mark.parametrize("filters", [ALL_FILTERS, {"price_max": 2}])
def test_widened_tries_that_all_fail_claim_nothing(filters):
    # The review's I1: an error never shows that we don't carry something (F44). A failed try is
    # not a try that came back empty, so the result makes no "nothing matched" claim: the model
    # sees the shopper's own empty result, as before widening, and retries with fewer filters
    # itself before any "we don't carry".
    kit = make_kit()
    kit.services.retriever = retriever = FailingRetries(lambda f: False)
    out = searched(kit, text="helmet", filters=filters)
    body = json.loads(out.content)
    assert body == {"catalogs": ["project-2020"], "hits": []}  # no note, no widened block
    assert out.summary == "No products found"  # not "even with fewer filters"
    assert not out.is_error and out.product_ids == []
    assert len(retriever.requests) > 1  # the retries did run, and every one failed


def test_a_widened_try_that_fails_leaves_no_claim_even_if_the_others_are_empty():
    class OneFails(RuleRetriever):
        def search(self, request):
            if request.filters.min_rating is None:
                self.requests.append(request)
                raise RuntimeError("boom")
            return super().search(request)

    kit = make_kit()
    kit.services.retriever = OneFails(lambda f: False)
    body = json.loads(searched(kit, text="helmet", filters=ALL_FILTERS).content)
    assert "note" not in body and "widened" not in body


def test_an_unexpected_failure_while_widening_leaves_the_empty_result(monkeypatch):
    # The review's M5: widening never turns a valid empty result into a failed search.
    from nackshop.agent import tools

    def broken(ctx, request):
        raise RuntimeError("can't start a thread")

    monkeypatch.setattr(tools, "_widen", broken)
    kit = make_kit()
    kit.services.retriever = RuleRetriever(lambda f: False)
    out = searched(kit, text="helmet", filters=ALL_FILTERS)
    assert json.loads(out.content) == {"catalogs": ["project-2020"], "hits": []}
    assert out.summary == "No products found" and out.searched == ["project-2020"]


def test_a_dropped_category_is_named_as_the_models_own_guess():
    # The review's M3: the category is the model's guess at a path, not a limit the shopper set.
    from nackshop.agent.tools import _widened_note

    note = _widened_note(("category",))
    assert "outside the category you searched (your guess, not the shopper's limit)" in note
    assert "don't meet" not in note
    both = _widened_note(("color", "category"))
    assert "outside the category you searched" in both
    assert "they don't meet the color filter: check each one against it" in both


def test_widening_stops_at_its_time_bound(monkeypatch):
    from nackshop.agent import tools

    monkeypatch.setattr(tools, "WIDEN_TIMEOUT_S", 0.2)
    kit = make_kit()
    kit.services.retriever = RuleRetriever(lambda f: f.min_rating is None, delay_s=1.0)
    started = time.monotonic()
    out = searched(kit, text="helmet", filters=ALL_FILTERS)
    assert time.monotonic() - started < 0.9
    assert json.loads(out.content) == {"catalogs": ALL_FILTERS["catalogs"], "hits": []}
    assert out.summary == "No products found"  # unfinished tries say nothing either way


def test_widening_stays_inside_the_search_timeout(monkeypatch):
    from nackshop.agent import tools

    monkeypatch.setattr(tools, "WIDEN_MARGIN_S", 1.0)
    kit = make_kit(settings=make_settings(tool_timeout_s=1.5))
    kit.services.retriever = RuleRetriever(lambda f: f.min_rating is None, delay_s=2.0)
    started = time.monotonic()
    out = searched(kit, text="helmet", filters=ALL_FILTERS)
    assert time.monotonic() - started < 1.2  # 1.5 s budget less the 1 s margin, then back
    assert not out.is_error and json.loads(out.content)["hits"] == []


def test_widening_reuses_the_query_vectors_it_already_has():
    from nackshop.agent.atlas import ReusedQueryEmbeddings
    from nackshop.testing import FakeEmbedder

    class Counting(FakeEmbedder):
        def __init__(self):
            super().__init__(dim=8)
            self.queries: list[str] = []
            self.photos = 0

        def embed_query(self, text):
            self.queries.append(text)
            return super().embed_query(text)

        def embed_images(self, images):
            self.photos += len(images)
            return super().embed_images(images)

    inner = Counting()
    embedder = ReusedQueryEmbeddings(inner)

    class Embedding(RuleRetriever):
        def search(self, request):
            embedder.embed_query(request.text)
            if request.image:
                embedder.embed_images([request.image])
            return super().search(request)

    kit = make_kit()
    kit.services.retriever = retriever = Embedding(lambda f: f.min_rating is None)
    out = searched(
        kit, photo=b"\xff\xd8 a photo", text="helmet", use_shopper_photo=True, filters=ALL_FILTERS
    )
    assert json.loads(out.content)["widened"]["dropped"] == ["min_rating"]
    assert len(retriever.requests) == 6  # six searches, one embedding of each query
    assert inner.queries == ["helmet"] and inner.photos == 1
